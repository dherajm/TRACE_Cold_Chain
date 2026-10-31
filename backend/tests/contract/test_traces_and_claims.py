"""TraceEntry and MaterialClaim contracts (AGENT_CONTRACTS.md §10.4; C-10, P-51, D-F resolved 2026-10-31).

Generic IDs only. Examples follow the owner-approved decision report: a
user-provided value, a derived value from several user inputs, a derived value
mixing simulated and user inputs, a claim without a value, contradictory
provenance, and a statement split into atomic claims.
"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.dossier.canonical import canonical_json
from app.models.common import Basis, Source
from app.models.dossier import ClaimReferences, MaterialClaim
from app.models.traces import TraceEntry, trace_id_for


def tid(name: str) -> str:
    return trace_id_for(f"/{name}")


def si(kind: str, ref_id: str, basis: str, value: Any = 1, path: str | None = None) -> dict[str, Any]:
    return {"ref": {"kind": kind, "id": ref_id, "path": path}, "basis": basis, "value": value, "rule_ids": ["R"]}


def traced(value: Any, basis: str, source: str, inputs: list[dict[str, Any]], trace_id: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "value": value, "null_meaning": None, "unit": "inventory_units", "basis": basis, "source": source,
        "supporting_inputs": inputs, "unknown_reason": None, "trace_id": trace_id,
    }
    if basis == "derived":
        counts: dict[str, int] = {}
        for item in inputs:
            counts[item["basis"]] = counts.get(item["basis"], 0) + 1
        out["basis_summary"] = counts
    return out


def refs(facts: list[str] = (), evidence: list[str] = (), quotes: list[str] = (), traces: list[str] = ()) -> dict[str, Any]:  # type: ignore[assignment]
    return {"fact_ids": list(facts), "evidence_ids": list(evidence), "quote_ids": list(quotes), "trace_ids": list(traces)}


def claim(**overrides: Any) -> dict[str, Any]:
    return {"claim_id": "clm-1", "section": 3, "kind": "quantity", "text": "Opening inventory: 4,000 inventory units",
            **overrides}


def from_value(value: dict[str, Any], references: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    return claim(value=value, basis=value["basis"], source=value["source"],
                 supporting_inputs=value["supporting_inputs"], references=references, **overrides)


# --- TraceEntry ------------------------------------------------------------------


def entry(**overrides: Any) -> dict[str, Any]:
    return {"trace_id": trace_id_for("/baseline_impact/stockout_day"), "source": "user_input",
            "output_ref": "/baseline_impact/stockout_day",
            "rule_id": "CLK-04", "rule_version": "clock-v1",
            "inputs": [si("fact", "f-demand", "user_provided", 420)], "intermediate_values": {"first_unmet_day": 11},
            **overrides}


def test_trace_entry_is_valid() -> None:
    e = TraceEntry.model_validate(entry())
    assert e.model_dump(mode="json")["rule_id"] == "CLK-04"
    assert canonical_json(e.model_dump(mode="json"))


@pytest.mark.parametrize("field", ["trace_id", "source", "output_ref", "rule_id", "rule_version", "inputs", "intermediate_values"])
def test_trace_entry_fields_are_required(field: str) -> None:
    data = entry()
    del data[field]
    with pytest.raises(ValidationError):
        TraceEntry.model_validate(data)


@pytest.mark.parametrize("field", ["output_ref", "rule_id", "rule_version"])
@pytest.mark.parametrize("blank", ["", "  "])
def test_trace_entry_identifiers_are_not_blank(field: str, blank: str) -> None:
    with pytest.raises(ValidationError):
        TraceEntry.model_validate(entry(**{field: blank}))


def test_trace_entry_rejects_trace_workflow_and_floats() -> None:
    with pytest.raises(ValidationError, match="trace_workflow"):
        TraceEntry.model_validate(entry(source="trace_workflow"))
    with pytest.raises(ValidationError):
        TraceEntry.model_validate(entry(intermediate_values={"rounded_from": 49.95}))


def test_trace_entry_records_fractions_as_integers() -> None:
    # EC-TTC-07: 333 x 1,500 bp = 49.95 before rounding is recorded as integers, never as a float.
    e = TraceEntry.model_validate(entry(rule_id="TC-02", rule_version="ttce-cost-v1",
                                        intermediate_values={"numerator": 499500, "denominator": 10000, "rounded": 50}))
    assert e.intermediate_values["rounded"] == 50


# --- MaterialClaim: the six example cases -----------------------------------------


def test_example_1_user_provided_value() -> None:
    value = traced(4000, "user_provided", "user_input", [])
    c = MaterialClaim.model_validate(from_value(value, refs(facts=["f-opening"])))
    assert (c.basis, c.source) == (Basis.USER_PROVIDED, Source.USER_INPUT)


def test_example_2_derived_from_several_user_inputs() -> None:
    inputs = [si("fact", f, "user_provided") for f in ("f-arrival", "f-demand", "f-opening", "f-safety")]
    value = traced(11, "derived", "user_input", inputs, trace_id=tid("tr-21"))
    c = MaterialClaim.model_validate(from_value(
        value, refs(facts=["f-arrival", "f-demand", "f-opening", "f-safety"], traces=[tid("tr-21")]), text="Stock-out day: Day 11"))
    assert c.source == Source.USER_INPUT and c.value is not None and c.value.basis_summary == {Basis.USER_PROVIDED: 4}


def test_example_3_derived_from_simulated_and_user_inputs_is_simulated() -> None:
    inputs = [si("profile_parameter", "leg-1", "simulated", 72, "/legs/0/travel_hours"), si("fact", "f-ready", "user_provided", 1)]
    value = traced(5, "derived", "simulated", inputs, trace_id=tid("tr-tt09"))
    c = MaterialClaim.model_validate(from_value(value, refs(facts=["f-ready"], traces=[tid("tr-tt09")]), text="Arrival day: Day 5"))
    assert c.source == Source.SIMULATED


def test_example_4_claim_without_value_keeps_its_own_provenance() -> None:
    c = MaterialClaim.model_validate(claim(
        section=5, kind="compliance_result", text="Candidate passes GDP-TEMP-01", value=None, basis="derived",
        source="simulated", supporting_inputs=[si("profile_parameter", "tcu-1", "simulated", "2-8", "/validated_range")],
        references=refs(traces=[tid("tr-gdp-01")])))
    assert c.value is None and c.references.trace_ids == [tid("tr-gdp-01")]


def test_example_5_contradictory_provenance_is_rejected() -> None:
    value = traced(420, "derived", "simulated", [si("profile_parameter", "p-1", "simulated")], trace_id=tid("tr-33"))
    bad = from_value(value, refs(traces=[tid("tr-33")]))
    bad.update(basis="user_provided", source="user_input", supporting_inputs=[])
    with pytest.raises(ValidationError, match="the value's basis"):
        MaterialClaim.model_validate(bad)


def test_example_6_composite_statement_as_atomic_claims() -> None:
    # "Arrives on Day 5 at a total cost of 1,367,500 EUR cents": two claims, each with its own provenance.
    arrival = traced(5, "derived", "simulated", [si("profile_parameter", "leg-1", "simulated")], trace_id=tid("tr-tt09"))
    cost = traced(1367500, "derived", "simulated", [si("profile_parameter", "rate-1", "simulated")], trace_id=tid("tr-tc05"))
    claims = [
        MaterialClaim.model_validate(from_value(arrival, refs(traces=[tid("tr-tt09")]), claim_id="clm-a", text="Arrival day: Day 5")),
        MaterialClaim.model_validate(from_value(cost, refs(traces=[tid("tr-tc05")]), claim_id="clm-b", section=4, kind="cost",
                                                text="Total cost: 1,367,500 EUR cents")),
    ]
    assert [c.references.trace_ids for c in claims] == [[tid("tr-tt09")], [tid("tr-tc05")]]


# --- MaterialClaim: other rules -----------------------------------------------------


@pytest.mark.parametrize(("field", "wrong"), [("basis", "simulated"), ("source", "user_input"), ("supporting_inputs", [])])
def test_claim_with_value_must_match_each_provenance_field(field: str, wrong: Any) -> None:
    value = traced(5, "derived", "simulated", [si("profile_parameter", "leg-1", "simulated")], trace_id=tid("tr-1"))
    data = from_value(value, refs(traces=[tid("tr-1")]))
    data[field] = wrong
    with pytest.raises(ValidationError):
        MaterialClaim.model_validate(data)


def test_supporting_inputs_must_be_identical_including_order() -> None:
    inputs = [si("fact", "f-a", "user_provided"), si("fact", "f-b", "user_provided")]
    value = traced(3, "derived", "user_input", inputs, trace_id=tid("tr-1"))
    data = from_value(value, refs(facts=["f-a", "f-b"], traces=[tid("tr-1")]))
    data["supporting_inputs"] = list(reversed(inputs))
    with pytest.raises(ValidationError, match="supporting_inputs"):
        MaterialClaim.model_validate(data)


def test_unknown_value_makes_the_claim_unknown() -> None:
    value = {"value": None, "null_meaning": None, "unit": "day", "basis": "unknown", "source": "user_input",
             "supporting_inputs": [si("fact", "f-closure", "user_provided", "unknown")], "unknown_reason": "closure duration unknown"}
    c = MaterialClaim.model_validate(from_value(value, refs(facts=["f-closure"]), text="Arrival day: Unknown"))
    assert c.basis == Basis.UNKNOWN
    with pytest.raises(ValidationError):
        MaterialClaim.model_validate({**from_value(value, refs(facts=["f-closure"])), "basis": "derived"})


def test_value_trace_must_be_referenced() -> None:
    value = traced(5, "derived", "simulated", [si("profile_parameter", "leg-1", "simulated")], trace_id=tid("tr-1"))
    with pytest.raises(ValidationError, match="value's trace entry"):
        MaterialClaim.model_validate(from_value(value, refs(traces=[tid("tr-2")])))


def test_derived_claim_without_value_needs_inputs_and_traces() -> None:
    base = claim(value=None, basis="derived", source="simulated", references=refs(traces=[tid("tr-1")]))
    with pytest.raises(ValidationError, match="needs supporting_inputs"):
        MaterialClaim.model_validate({**base, "supporting_inputs": []})
    with pytest.raises(ValidationError):
        MaterialClaim.model_validate({**base, "supporting_inputs": [si("profile_parameter", "p", "simulated")],
                                      "references": refs(facts=["f-x"])})


def test_direct_fact_evidence_and_quote_inputs_must_be_referenced() -> None:
    inputs = [si("fact", "f-a", "user_provided"), si("evidence", "ev-1", "unverified_evidence"), si("quote", "q-1", "user_provided")]
    value = traced(9, "derived", "user_input", inputs, trace_id=tid("tr-1"))
    assert MaterialClaim.model_validate(from_value(value, refs(["f-a"], ["ev-1"], ["q-1"], [tid("tr-1")])))
    with pytest.raises(ValidationError, match="evidence 'ev-1' is an input but not referenced"):
        MaterialClaim.model_validate(from_value(value, refs(["f-a"], [], ["q-1"], [tid("tr-1")])))


@pytest.mark.parametrize("trace_ids", [sorted([tid("1"), tid("2")], reverse=True), [tid("1"), tid("1")],
                                       sorted([tid("a"), tid("b"), tid("c")], reverse=True)])
def test_reference_lists_are_code_point_sorted_and_unique(trace_ids: list[str]) -> None:
    with pytest.raises(ValidationError, match="Unicode code-point order"):
        ClaimReferences.model_validate(refs(traces=trace_ids))
    ordered = sorted(tid(name) for name in ("B", "a", "b", "é"))
    assert ClaimReferences.model_validate(refs(traces=ordered)).trace_ids == ordered


def test_claim_needs_at_least_one_reference() -> None:
    value = traced(4000, "user_provided", "user_input", [])
    with pytest.raises(ValidationError, match="at least one reference"):
        MaterialClaim.model_validate(from_value(value, refs()))


@pytest.mark.parametrize("section", [0, 2, 8, 9, 10, True, "3"])
def test_claims_belong_to_sections_1_and_3_to_7(section: Any) -> None:
    value = traced(4000, "user_provided", "user_input", [])
    with pytest.raises(ValidationError):
        MaterialClaim.model_validate(from_value(value, refs(facts=["f-opening"]), section=section))


def test_claim_rejects_trace_workflow_and_blank_text() -> None:
    base = claim(value=None, basis="user_provided", source="trace_workflow", supporting_inputs=[], references=refs(facts=["f"]))
    with pytest.raises(ValidationError, match="trace_workflow"):
        MaterialClaim.model_validate(base)
    with pytest.raises(ValidationError):
        MaterialClaim.model_validate({**base, "source": "user_input", "text": "  "})


def test_claim_round_trips_through_canonical_json() -> None:
    value = traced(5, "derived", "simulated", [si("profile_parameter", "leg-1", "simulated")], trace_id=tid("tr-1"))
    c = MaterialClaim.model_validate(from_value(value, refs(traces=[tid("tr-1")])))
    dumped = c.model_dump(mode="json")
    assert MaterialClaim.model_validate(dumped) == c
    assert canonical_json(dumped) == canonical_json(MaterialClaim.model_validate(dumped).model_dump(mode="json"))


# --- P-40: claim kinds are exactly the spec §7.7 list -----------------------------

SPEC_KINDS = ["number", "date", "time", "quantity", "cost", "duration", "compliance_result", "external_event_statement"]


@pytest.mark.parametrize("kind", SPEC_KINDS)
def test_every_spec_claim_kind_is_accepted(kind: str) -> None:
    value = traced(4000, "user_provided", "user_input", [])
    assert MaterialClaim.model_validate(from_value(value, refs(facts=["f-opening"]), kind=kind)).kind == kind


@pytest.mark.parametrize(
    "kind",
    ["", "Quantity", "compliance result", "external event", "rationale", "percentage", "estimate", None, 3],
)
def test_other_claim_kinds_are_rejected(kind: Any) -> None:
    value = traced(4000, "user_provided", "user_input", [])
    with pytest.raises(ValidationError):
        MaterialClaim.model_validate(from_value(value, refs(facts=["f-opening"]), kind=kind))
