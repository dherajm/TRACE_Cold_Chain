"""Derived facts in dossier claims (FR-SEN-11, FR-DOS-02, FR-TRC-01; D-F; owner decision 2026-10-31).

Facts come from real interpreter runs. A derived fact is claimed through its
SEN-DER-01 entry, so every claim on it, or on an output computed from it, carries
the complete upstream trace and the direct-input facts, never the derived fact's
own ID. The TF-1 claims and golden values outside section 1 are unchanged.
"""

import copy
from collections.abc import Sequence
from functools import cache
from typing import Any

import pytest

from app.analyzers.transport_disruption.dossier import IMPACT_FIELDS, fact_claim_kinds
from app.dossier.canonical import compute_dossier_version
from app.dossier.validator import validate_dossier
from app.engines.stockout.boundary import clock_input_sources_by_ref, inventory_impact, run_clock_request
from app.engines.stockout.clock import _ClockResult
from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.engines.stockout.trace import clock_trace_drafts
from app.interpreter.rules import DERIVATION_RULE_TABLE
from app.interpreter.trace import derivation_input_sources, derivation_trace_drafts, derived_inputs
from app.models.common import Basis, ClaimKind, Source
from app.models.dossier import MaterialClaim
from app.models.dossier_document import DossierBlocked, value_claim
from app.models.facts import Fact
from app.models.inventory import ClockRequest
from app.models.output_layout import BASELINE_ARRIVAL, DERIVED_INPUTS, baseline_impact, derived_input
from app.models.provenance import InputRef, InputValue, TracedValue
from app.models.traces import TraceEntry, trace_id_for
from app.traces.builder import Trace, build_trace
from app.traces.closure import closure_resolver
from app.traces.positions import validate_run_trace
from app.traces.registry import compose_rule_versions
from tests.regression.test_tf1_variants import _variant
from tests.unit.compliance.contract_builders import Pipeline
from tests.unit.dossier.contract_builders import DossierRun
from tests.unit.interpreter.builders import adapter_fact, context
from tests.unit.interpreter.derived_builders import derived_facts, named
from tests.unit.traces.test_registry import versions

ARRIVAL = derived_input("new_arrival_day")
TF1_INVENTORY = {"opening_inventory": 6000, "daily_demand": 500, "safety_stock": 1000}


def tf1_facts(**ctx: Any) -> list[Fact]:
    """TF-1's destination inventory, entered at runtime, with the current plan's Day 38 derived as 30 + 8.

    With adapter facts, the original arrival day comes from the adapter (simulated) instead of the user.
    """
    return derived_facts(None if ctx else 30, 8, context(**ctx) if ctx else None, **TF1_INVENTORY)


@cache
def runs() -> tuple[DossierRun, DossierRun]:
    facts = tf1_facts()
    return DossierRun(Pipeline(_variant("V1"))), DossierRun(Pipeline(_variant("V1"), facts=facts), facts=facts)


def claim_named(run: DossierRun, name: str) -> MaterialClaim:
    (claim,) = [c for c in run.dossier.sections[0].claims if c.text.startswith(f"{name}:")]
    return claim


def closure(trace_id: str | None, inputs: Sequence[Any], entries: Sequence[TraceEntry]) -> tuple[list[str], list[str]]:
    """An independent walk of the run_output graph: (fact IDs, trace IDs) reachable from a value."""
    by_id = {e.trace_id: e for e in entries}
    facts, traces, todo = set(), set(), [trace_id] if trace_id else []
    pending = list(inputs)
    while todo or pending:
        while pending:
            item = pending.pop()
            if item.ref.kind == "fact":
                facts.add(item.ref.id)
            elif item.ref.kind == "run_output":
                todo.append(item.ref.id)
        if todo:
            current = todo.pop()
            if current not in traces:
                traces.add(current)
                pending.extend(by_id[current].inputs)
    return sorted(facts), sorted(traces)


# --- TF-1 with an interpreter-derived arrival in section 1 -------------------------------------------------------------


def test_the_dossier_validates_and_the_run_trace_has_no_gaps() -> None:
    _, run = runs()
    assert run.validate().model_dump() == {"valid": True, "errors": []}
    assert validate_run_trace(run.pipeline.document(), run.pipeline.trace) == []
    assert run.pipeline.trace.by_output_ref[ARRIVAL].rule_id == "SEN-DER-01"


def test_the_derived_fact_claim_carries_its_derivation() -> None:
    _, run = runs()
    facts = run.request.scenario_facts
    claim = claim_named(run, "new_arrival_day")
    assert (claim.kind, claim.basis, claim.source, claim.text) == (ClaimKind.DATE, Basis.DERIVED, Source.USER_INPUT,
                                                                   "new_arrival_day: 38 day")
    assert claim.value is not None and claim.value.trace_id == trace_id_for(ARRIVAL)
    assert claim.references.trace_ids == [trace_id_for(ARRIVAL)]
    parents = sorted([named(facts, "original_arrival_day").fact_id, named(facts, "delay_days").fact_id])
    assert claim.references.fact_ids == parents
    assert [i.ref.id for i in claim.supporting_inputs] == parents and {i.rule_ids[0] for i in claim.supporting_inputs} == {"SEN-DER-01"}


def test_direct_inputs_stay_echoes_and_no_claim_names_a_derived_fact_by_id() -> None:
    _, run = runs()
    derived_id = named(run.request.scenario_facts, "new_arrival_day").fact_id
    original = claim_named(run, "original_arrival_day")
    assert original.value is not None and original.value.trace_id is None and original.references.trace_ids == []
    assert all(derived_id not in c.references.fact_ids for s in run.dossier.sections for c in s.claims)


def test_tf1_claims_outside_section_1_are_unchanged() -> None:
    plain, derived = runs()
    for number in (2, 3, 4, 5, 6, 7, 8, 10):
        assert derived.dossier.sections[number - 1] == plain.dossier.sections[number - 1], number
    approval = [s.content for s in (plain.dossier.sections[8], derived.dossier.sections[8])]
    assert [{k: v for k, v in c.items() if k != "dossier_version"} for c in approval] == [
        {k: v for k, v in approval[0].items() if k != "dossier_version"}] * 2  # only the version moves
    texts = [c.text for c in derived.dossier.sections[2].claims]
    assert {"Current-plan arrival: 38 day", "Stock-out day: 13 day", "Unmet demand before arrival: 12500 inventory_units",
            "Extra units to maintain safety stock: 13500 inventory_units"} <= set(texts)
    assert derived.dossier.recommended_candidate_id == "ALT-AIR"


def test_dossier_versions_are_deterministic() -> None:
    plain, derived = runs()
    facts = tf1_facts()
    again = DossierRun(Pipeline(_variant("V1"), facts=facts), facts=facts)
    assert again.dossier.dossier_version == derived.dossier.dossier_version == compute_dossier_version(derived.dossier)
    assert [e.trace_id for e in again.pipeline.trace.entries] == [e.trace_id for e in derived.pipeline.trace.entries]
    assert derived.dossier.dossier_version != plain.dossier.dossier_version  # section 1 differs


def test_simulated_and_user_parents_give_a_simulated_claim() -> None:
    facts = tf1_facts(adapter_facts=(adapter_fact("original_arrival_day", 30, "day"),))
    run = DossierRun(Pipeline(_variant("V1"), facts=facts), facts=facts)
    claim = claim_named(run, "new_arrival_day")
    assert claim.source == Source.SIMULATED and sorted(i.basis for i in claim.supporting_inputs) == sorted(
        [Basis.SIMULATED, Basis.USER_PROVIDED])
    assert "ad-1" in claim.references.fact_ids and run.validate().valid


def test_a_claim_reading_a_derived_fact_by_its_id_fails_validation() -> None:
    _, run = runs()
    derived_id = named(run.request.scenario_facts, "new_arrival_day").fact_id
    data = copy.deepcopy(run.dossier.model_dump(mode="json"))
    original = next(c for c in data["sections"][0]["claims"] if c["text"].startswith("original_arrival_day:"))
    original["references"]["fact_ids"] = sorted([*original["references"]["fact_ids"], derived_id])
    errors = run.validate(data).errors
    assert ("missing_trace", 1) in [(e.code, e.section) for e in errors]
    assert any("not through its SEN-DER-01 trace entry" in e.message for e in errors)


def test_a_derived_input_without_its_entry_is_a_trace_gap_in_section_1() -> None:
    plain, derived = runs()
    gaps = validate_run_trace(derived.pipeline.document(), plain.pipeline.trace)
    assert [g.output_ref for g in gaps] == [ARRIVAL]
    validation = validate_dossier(derived.dossier, resolve=derived.resolve, known=derived.known(),
                                  trace_gaps=[(g.output_ref, g.reason) for g in gaps],
                                  recovery=derived.pipeline.planner, compliance=derived.pipeline.compliance)
    assert [(e.code, e.section) for e in validation.errors] == [("missing_trace", 1)]


# --- AC-19: several claims on one derived arrival (no route plan) -----------------------------------------------------


def fact_input(fact: Fact) -> "InputValue[Any]":
    return InputValue(value=fact.value, basis=fact.basis, source=fact.source,
                      ref=InputRef(kind="fact", id=fact.fact_id, path=None), supporting_inputs=[], assumption_kind=None,
                      rationale=None, evidence_ids=[])


@cache
def ac19() -> tuple[list[Fact], Trace, "TracedValue[Any]", Any]:
    facts = derived_facts(9, 6)  # opening 3,000, demand 250, safety stock 500, receipts none
    derivations = derivation_trace_drafts(facts, prefix=DERIVED_INPUTS)
    registry = compose_rule_versions([DERIVATION_RULE_TABLE, CLOCK_RULE_TABLE], versions=versions())
    first = build_trace(derivations, rule_versions=registry, input_sources=derivation_input_sources(facts))
    arrival = derived_inputs(facts, first.by_output_ref, prefix=DERIVED_INPUTS)["new_arrival_day"]
    clock = ClockRequest(
        opening_inventory=fact_input(named(facts, "opening_inventory")), daily_demand=fact_input(named(facts, "daily_demand")),
        safety_stock=fact_input(named(facts, "safety_stock")), receipts=[],
        arrival_day=InputValue(value=arrival.value, basis=Basis.DERIVED, source=arrival.source,
                               ref=InputRef(kind="run_output", id=trace_id_for(ARRIVAL), path=ARRIVAL),
                               supporting_inputs=list(arrival.supporting_inputs), assumption_kind=None, rationale=None,
                               evidence_ids=[]))
    kernel = run_clock_request(clock)
    assert isinstance(kernel, _ClockResult)
    trace = build_trace([*derivations, *clock_trace_drafts(clock, kernel, prefix=baseline_impact())], rule_versions=registry,
                        input_sources={**derivation_input_sources(facts), **clock_input_sources_by_ref(clock)})
    return facts, trace, arrival, inventory_impact(clock, kernel, trace.by_output_ref, prefix=baseline_impact())


def impact_value(impact: Any, field: str) -> "TracedValue[Any]":
    node = impact
    for part in field.split("/"):
        node = getattr(node, part)
    return node  # type: ignore[no-any-return]


def test_ac19_golden_values_come_from_the_derived_arrival() -> None:
    _, _, arrival, impact = ac19()
    assert (arrival.value, arrival.basis) == (15, Basis.DERIVED)
    assert [impact_value(impact, f).value for f, _, _ in IMPACT_FIELDS] == [12, 11, 13, 12, 2, 500, 0, 500, 13, 1000, 11]


def test_the_baseline_arrival_is_an_alias_of_the_derived_input() -> None:
    _, trace, arrival, impact = ac19()
    document = {"derived_inputs": {"new_arrival_day": arrival.model_dump(mode="json")},
                "analyzer_output": {"baseline_arrival": arrival.model_dump(mode="json"),
                                    "baseline_impact": impact.model_dump(mode="json")}}
    assert validate_run_trace(document, trace) == []
    wrong = copy.deepcopy(document)
    wrong["analyzer_output"]["baseline_arrival"]["value"] = 16
    assert [g.output_ref for g in validate_run_trace(wrong, trace)] == [BASELINE_ARRIVAL]


def test_many_claims_on_one_derived_fact_each_carry_the_complete_closure() -> None:
    facts, trace, arrival, impact = ac19()
    resolve = closure_resolver(trace.entries)
    claims = [value_claim(section=3, kind=ClaimKind.DATE, key="baseline_arrival", text="arrival", value=arrival,
                          resolve=resolve)]
    claims += [value_claim(section=3, kind=kind, key=f"baseline_impact/{field}", text=label,
                           value=impact_value(impact, field), resolve=resolve) for field, kind, label in IMPACT_FIELDS]
    parents = {named(facts, "original_arrival_day").fact_id, named(facts, "delay_days").fact_id}
    derived_id = named(facts, "new_arrival_day").fact_id
    reading_arrival = [c for c in claims if trace_id_for(ARRIVAL) in c.references.trace_ids]
    assert len(reading_arrival) == 11  # the arrival and ten metrics; not days of cover, which reads no arrival (CLK-02)
    for claim in claims:
        assert claim.value is not None
        expected_facts, expected_traces = closure(claim.value.trace_id, claim.supporting_inputs, trace.entries)
        assert (claim.references.fact_ids, claim.references.trace_ids) == (expected_facts, expected_traces)
        assert derived_id not in claim.references.fact_ids
        if claim in reading_arrival:
            assert parents <= set(claim.references.fact_ids)


def test_days_of_cover_does_not_depend_on_the_derivation() -> None:
    facts, trace, _, impact = ac19()
    cover = impact_value(impact, "days_of_cover")
    claim = value_claim(section=3, kind=ClaimKind.DURATION, key="cover", text="cover", value=cover,
                        resolve=closure_resolver(trace.entries))
    assert trace_id_for(ARRIVAL) not in claim.references.trace_ids
    assert not {named(facts, n).fact_id for n in ("original_arrival_day", "delay_days")} & set(claim.references.fact_ids)


# --- Claim kinds of day-unit facts (P-06: one unit `day`) ----------------------------------------------------------------


def test_day_numbers_are_dates_and_day_counts_are_durations() -> None:
    _, run = runs()
    kinds = {name: claim_named(run, name).kind for name in ("original_arrival_day", "delay_days", "new_arrival_day")}
    assert kinds == {"original_arrival_day": ClaimKind.DATE, "delay_days": ClaimKind.DURATION,
                     "new_arrival_day": ClaimKind.DATE}
    assert claim_named(run, "delay_days").text == "delay_days: 8 day"
    assert fact_claim_kinds()["ready_day"] == ClaimKind.DATE and "scheduled_receipts" not in fact_claim_kinds()


def test_a_day_fact_without_a_declared_kind_is_blocked() -> None:
    facts = tf1_facts()
    pipeline = Pipeline(_variant("V1"), facts=facts)
    with pytest.raises(DossierBlocked, match="claim kind is not declared"):
        DossierRun(pipeline, facts=facts, claim_kinds={})
