"""Compliance contract path for transport subjects, and REC-SELECT-01 (contracts §7.3, §7.4, §8.3; C-09, G-1).

TF-1 runs through the TTCE, Planner, and Compliance contract paths and the
recommendation, into one trace. Rule results must equal the kernel's, every
rule is shown passing and failing, and the recommendation is the
highest-ranked compliant candidate.
"""

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from app.compliance.boundary import run_compliance_request
from app.compliance.framework import RulePackUnavailable
from app.compliance.rules import COMPLIANCE_RULE_TABLE, rule_pack_table
from app.models.common import Source, parse_json_pointer
from app.models.compliance import ComplianceRequest, ComplianceResult, ComplianceSubject
from app.models.output_layout import compliance, get_at
from app.traces.positions import validate_run_trace
from app.traces.registry import RuleRegistryError, compose_rule_versions
from tests.regression.test_tf1_variants import _variant
from tests.regression.tf1_network import compliance as kernel_compliance
from tests.unit.compliance.contract_builders import RECOMMENDED, RULE_PACK, Pipeline
from tests.unit.traces.test_registry import versions

ALL = ("ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR", "ALT-SUEZ")
NONE: dict[str, set[str]] = {cid: set() for cid in ALL}
SHIPMENT_EXCURSION = [{"leg_index": None, "min_c": 12, "max_c": 12, "duration_hours": 6}]


def run(name: str, **options: Any) -> Pipeline:
    return Pipeline(_variant(name), **options)


def raw_refs(p: Pipeline, pointer: str) -> set[tuple[str, str, str | None]]:
    found: set[tuple[str, str, str | None]] = set()
    for item in p.trace.entry(pointer).inputs:
        if item.ref.kind == "run_output":
            found |= raw_refs(p, item.ref.path or "")
        else:
            found.add((item.ref.kind, item.ref.id, item.ref.path))
    return found


def rule(cid: str, rule_id: str) -> str:
    return compliance(cid, "rule_results", rule_id)


# --- TF-1 golden results through the contract path -----------------------------------------------------


@pytest.mark.parametrize(("name", "options", "failing", "recommended"), [
    ("V1", {}, NONE, "ALT-AIR"),
    ("V2", {}, NONE, "ALT-AIR"), ("V8", {}, NONE, "ALT-AIR"), ("V9", {}, NONE, "ALT-AIR"),
    ("V10", {}, NONE, "ALT-AIR"), ("V13", {}, NONE, "ALT-AIR"),
    ("V3", {}, {**NONE, "ALT-SUEZ": {"GDP-TRANSIT-01"}}, "ALT-AIR"),
    ("V4", {}, {**NONE, "ALT-SUEZ": {"GDP-TRANSIT-01"}}, "ALT-AIR"),
    ("V5", {}, {**NONE, "ALT-AIR": {"GDP-TRANSIT-01"}}, "ALT-SEAAIR"),
    ("V1", {"ambient_overrides": {"SEG-EURASIA-RAIL": (-25, 25)}}, {**NONE, "ALT-RAIL": {"GDP-TEMP-04"}}, "ALT-AIR"),
    ("V1", {"excursions": SHIPMENT_EXCURSION}, {cid: {"GDP-TEMP-04"} for cid in ALL}, None),
    ("V11", {}, {**NONE, "ALT-RAIL": {"GDP-TRANSIT-01"}}, "ALT-AIR"),
    ("V12", {}, {**NONE, "ALT-AIR": {"GDP-TRANSIT-01"}}, "ALT-SEAAIR"),
])
def test_tf1_failing_rules_and_recommendation(name: str, options: dict[str, Any], failing: dict[str, set[str]],
                                              recommended: str | None) -> None:
    p = run(name, **options)
    assert (p.failing(), p.recommended) == (failing, recommended)
    assert validate_run_trace(p.document(), p.trace) == []


@pytest.mark.parametrize("name", ["V1", "V3", "V4", "V5", "V11", "V12"])
def test_rule_results_equal_the_kernels(name: str) -> None:
    contract = run(name).compliance
    kernel = kernel_compliance(_variant(name))
    for cid, result in kernel.items():
        assert [(r.rule_id, r.passed, r.reason) for r in result.rule_results] == [
            (r.rule_id, r.passed, r.reason) for r in contract[cid].rule_results.values()]
        assert contract[cid].compliant == result.compliant


def test_versions_follow_c09_g1v_and_c11() -> None:
    p = run("V1")
    by_family = {e.rule_id.split("-")[0]: e.rule_version for e in p.trace.entries if e.rule_id[:3] in ("GDP", "CMP", "REC")}
    assert by_family == {"GDP": "v2", "CMP": "compliance-engine-v1", "REC": "recovery-planner-v1"}
    entry = p.trace.entry(rule("ALT-AIR", "GDP-TEMP-01"))
    assert entry.intermediate_values == {"rule_set_version": "gdp_cold_chain_demo-v2-thresholds-1"}
    config = [i for i in entry.inputs if i.ref.kind == "config"]
    assert {(i.ref.id, i.ref.path) for i in config} == {("gdp_cold_chain_demo-v2-thresholds-1", "/thresholds/product_min_c"),
                                                        ("gdp_cold_chain_demo-v2-thresholds-1", "/thresholds/product_max_c")}


def test_gdp_rules_need_the_run_to_record_their_pack() -> None:
    with pytest.raises(RuleRegistryError, match="does not record rule pack"):
        compose_rule_versions((COMPLIANCE_RULE_TABLE, rule_pack_table(RULE_PACK)), versions=versions())
    other = RULE_PACK.model_copy(update={"rule_pack_id": "other_pack"})
    with pytest.raises(RuleRegistryError, match="more than one rule pack"):
        compose_rule_versions((rule_pack_table(RULE_PACK), rule_pack_table(other)), versions=versions(rule_packs=[
            {"rule_pack_id": p.rule_pack_id, "rule_pack_version": "v2", "rule_set_version": "x"} for p in (RULE_PACK, other)]))


# --- Every rule passes and fails --------------------------------------------------------------------------------


@pytest.mark.parametrize(("rule_id", "options", "reason"), [
    ("GDP-TEMP-01", {"changes": {"tcus/TCU-AIR-P1/product": [0, 8]}}, "not_met"),
    ("GDP-TEMP-01", {"changes": {"tcus/TCU-AIR-P1/product": [None, None]}}, "insufficient_data"),
    ("GDP-TEMP-02", {"excursions": [{"leg_index": None, "min_c": 0, "max_c": 5, "duration_hours": 2}]}, "not_met"),
    ("GDP-TEMP-03", {"changes": {"tcus/TCU-AIR-P1/monitoring": False}}, "not_met"),
    ("GDP-TEMP-03", {"changes": {"tcus/TCU-AIR-P1/monitoring": None}}, "insufficient_data"),
    ("GDP-TEMP-04", {"ambient_overrides": {"SEG-AIR-AIRPORT-O-AIRPORT-D": (-40, 25)}}, "not_met"),
    ("GDP-TEMP-04", {"ambient_overrides": {"SEG-AIR-AIRPORT-O-AIRPORT-D": ("unknown", 25)}}, "insufficient_data"),
    ("GDP-PARTNER-01", {"changes": {"carriers/CAR-AIR": False}}, "not_met"),
    ("GDP-PARTNER-01", {"changes": {"carriers/CAR-AIR": None}}, "insufficient_data"),
    ("GDP-PARTNER-02", {"changes": {"gdp_authorized_nodes": ["ORIGIN", "DEST", "AIRPORT-D"]}}, "not_met"),
    ("GDP-TRANSIT-01", {"changes": {"tcus/TCU-AIR-P1/validated_duration_hours": 60}}, "not_met"),
    ("GDP-STATUS-01", {"flags": {"released": False}}, "not_met"),
    ("GDP-STATUS-01", {"flags": {"released": "unknown"}}, "insufficient_data"),
    ("GDP-TRACE-01", {"flags": {"batch_traceable": False}}, "not_met"),
])
def test_each_rule_fails_and_otherwise_passes(rule_id: str, options: dict[str, Any], reason: str) -> None:
    passing = run("V1").compliance["ALT-AIR"].rule_results[rule_id]
    failing = run("V1", **options).compliance["ALT-AIR"].rule_results[rule_id]
    assert passing.passed and passing.reason.startswith("met")
    assert not failing.passed and failing.reason.startswith(reason)


# --- Per-output inputs ------------------------------------------------------------------------------------------


def test_transit_01_reads_the_tt10_usage_and_each_validated_duration() -> None:
    p = run("V1")
    paths = {i.ref.path for i in p.trace.entry(rule("ALT-AIR", "GDP-TRANSIT-01")).inputs}
    assert "/analyzer_output/transport_estimates/alternatives/ALT-AIR/tcu_usage/TCU-AIR-P1" in paths
    assert "/validated_duration_hours" in paths


def test_transit_01_with_unknown_usage_reads_only_the_usage() -> None:
    p = run("V4")
    entry = p.trace.entry(rule("ALT-SUEZ", "GDP-TRANSIT-01"))
    assert {i.ref.path for i in entry.inputs} == {"/analyzer_output/transport_estimates/alternatives/ALT-SUEZ/tcu_usage/TCU-REEFER-1"}
    assert ("fact", "DIS-RED-SEA", "/duration_days") in raw_refs(p, entry.output_ref)  # the cause, transitively


def test_transit_01_of_quoted_transit_reads_the_quote_through_the_placeholder() -> None:
    p = run("V11", sources={"Q-RAIL": Source.USER_INPUT})
    entry = p.trace.entry(rule("ALT-RAIL", "GDP-TRANSIT-01"))
    assert ("quote", "Q-RAIL", "/quoted_transit_hours") in raw_refs(p, entry.output_ref)


def test_partner_02_reads_a_node_only_where_handling_is_above_zero() -> None:
    p = run("V1")
    nodes = {i.ref.id for i in p.trace.entry(rule("ALT-AIR", "GDP-PARTNER-02")).inputs if i.ref.path == "/gdp_authorized"}
    assert nodes == {"AIRPORT-O", "AIRPORT-D"}  # the last leg to DEST has 0 handling hours


def test_status_and_trace_read_only_their_flag() -> None:
    p = run("V1")
    for rule_id, path in (("GDP-STATUS-01", "/released"), ("GDP-TRACE-01", "/batch_traceable")):
        assert {(i.ref.id, i.ref.path) for i in p.trace.entry(rule("ALT-AIR", rule_id)).inputs} == {("f-shipment", path)}


def test_aggregate_reads_every_rule_and_the_regulatory_profile() -> None:
    p = run("V5")
    entry = p.trace.entry(compliance("ALT-AIR", "compliant"))
    paths = {i.ref.path for i in entry.inputs if i.ref.kind == "run_output"}
    assert paths == {rule("ALT-AIR", r) for r in RULE_PACK.rules}
    assert ("fact", "f-regulatory_profile") in {(i.ref.kind, i.ref.id) for i in entry.inputs}
    assert entry.intermediate_values == {"failing_rules": ["GDP-TRANSIT-01"]}


def test_config_thresholds_do_not_decide_the_source() -> None:
    p = run("V1", sources={"f-excursions": Source.USER_INPUT})
    assert p.trace.entry(rule("ALT-AIR", "GDP-TEMP-02")).source == Source.USER_INPUT  # excursions + config only


@pytest.mark.parametrize("name", ["V1", "V5"])
def test_inputs_a_rule_does_not_list_never_change_it(name: str) -> None:
    # Exclusion sensitivity (spec §15.3) over the subject's own values.
    p = run(name)
    base = p.document()
    edits: list[tuple[dict[str, Any], tuple[str, str, str | None]]] = [
        ({"flags": {"released": False}}, ("fact", "f-shipment", "/released")),
        ({"flags": {"batch_traceable": False}}, ("fact", "f-shipment", "/batch_traceable")),
        ({"excursions": SHIPMENT_EXCURSION}, ("fact", "f-excursions", None)),
        ({"ambient_overrides": {"SEG-AIR-AIRPORT-O-AIRPORT-D": (-40, 25)}},
         ("fact", "f-ambient-SEG-AIR-AIRPORT-O-AIRPORT-D", None)),
    ]
    for options, ref in edits:
        other = run(name, **options).document()
        for entry in p.trace.entries:
            if not entry.output_ref.startswith("/compliance_results"):
                continue
            refs = raw_refs(p, entry.output_ref)
            if ref not in refs and not (ref[0] == "fact" and ref[1].startswith("f-ambient") and any(
                    r[1] == "climate-spring_autumn" for r in refs)):
                tokens = parse_json_pointer(entry.output_ref)
                assert get_at(other, tokens) == get_at(base, tokens), (entry.output_ref, ref)


# --- Recommendation (REC-SELECT-01) -----------------------------------------------------------------------------


def test_selection_reads_every_rank_and_compliance_down_to_the_selected() -> None:
    p = run("V5")
    entry = p.trace.entry(RECOMMENDED)
    compliant = {i.ref.path for i in entry.inputs if (i.ref.path or "").endswith("/compliant")}
    assert compliant == {compliance("ALT-AIR", "compliant"), compliance("ALT-SEAAIR", "compliant")}
    assert sum(1 for i in entry.inputs if (i.ref.path or "").endswith("/rank")) == len(ALL)
    assert entry.intermediate_values["selected"] == "ALT-SEAAIR"
    assert entry.intermediate_values["checked"] == ["ALT-AIR", "ALT-SEAAIR"]


def test_no_compliant_candidate_is_a_traced_null() -> None:
    p = run("V1", excursions=SHIPMENT_EXCURSION)
    entry = p.trace.entry(RECOMMENDED)
    assert p.recommended is None and entry.intermediate_values["selected"] is None
    assert len(entry.intermediate_values["checked"]) == len(ALL)  # type: ignore[arg-type]


def test_unranked_candidates_are_never_recommended() -> None:
    p = run("V4")  # SUEZ is unranked; its compliance is evaluated but never read by the selection
    entry = p.trace.entry(RECOMMENDED)
    assert compliance("ALT-SUEZ", "compliant") not in {i.ref.path for i in entry.inputs}


# --- Models ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [
    lambda d: d.update(compliant=False),
    lambda d: d.update(compliance_status="non_compliant"),
    lambda d: d["rule_results"]["GDP-TEMP-01"].update(reason="not_met: x"),
    lambda d: d["rule_results"].update({"X": d["rule_results"]["GDP-TEMP-01"]}),
    lambda d: d.update(rule_results={}),
    lambda d: d.update(source="trace_workflow"),
])
def test_inconsistent_compliance_results_are_rejected(change: Any) -> None:
    data = copy.deepcopy(run("V1").compliance["ALT-AIR"].model_dump(mode="json"))
    change(data)
    with pytest.raises(ValidationError):
        ComplianceResult.model_validate(data)


def subject_data() -> dict[str, Any]:
    return copy.deepcopy(run("V1").compliance_request.candidates[0].model_dump(mode="json"))


@pytest.mark.parametrize("change", [
    lambda d: d.update(candidate_id="ALT-X"),
    lambda d: d["legs"][0].update(tcu=None),
    lambda d: d["legs"].pop(),
    lambda d: d.update(tcu_usage={}),
    lambda d: d["excursions"].update(value="unknown"),
])
def test_subjects_must_match_their_route(change: Any) -> None:
    data = subject_data()
    change(data)
    with pytest.raises(ValidationError):
        ComplianceSubject.model_validate(data)


def test_requests_need_a_known_profile_and_unique_candidates() -> None:
    data = run("V1").compliance_request.model_dump(mode="json")
    with pytest.raises(ValidationError):
        ComplianceRequest.model_validate({**data, "regulatory_profile": {**data["regulatory_profile"], "value": "unknown"}})
    with pytest.raises(ValidationError):
        ComplianceRequest.model_validate({**data, "candidates": data["candidates"] + data["candidates"][:1]})


def test_an_invalid_rule_pack_fails_closed() -> None:
    request = run("V1").compliance_request
    broken = request.model_copy(update={"rule_pack_config": RULE_PACK.model_copy(update={"rules": ["GDP-TEMP-01"]})})
    with pytest.raises(RulePackUnavailable):
        run_compliance_request(broken)


def test_results_round_trip_and_are_frozen() -> None:
    result = run("V3").compliance["ALT-SUEZ"]
    assert ComplianceResult.model_validate_json(result.model_dump_json()) == result
    with pytest.raises(ValidationError):
        result.compliant = True  # type: ignore[misc]


def test_tf1_pipeline_is_deterministic() -> None:
    first, second = run("V5"), run("V5")
    assert [e.model_dump(mode="json") for e in first.trace.entries] == [e.model_dump(mode="json") for e in second.trace.entries]
    assert first.document() == second.document()


# --- Threshold basis (owner decision 2026-10-31: this pack only) -----------------------------------------------


def test_threshold_inputs_carry_the_exact_values_read_with_an_assumption_basis() -> None:
    p = run("V1")
    config = {i.ref.path: (i.value, i.basis) for i in p.trace.entry(rule("ALT-AIR", "GDP-TEMP-02")).inputs
              if i.ref.kind == "config"}
    assert config == {"/thresholds/freezing_max_c": (RULE_PACK.thresholds.freezing_max_c, "assumption")}


def test_another_packs_thresholds_have_no_approved_basis() -> None:
    from app.compliance.trace import ComplianceTraceError, compliance_trace_drafts

    p = run("V1")
    other = RULE_PACK.model_copy(update={"rule_pack_version": "v3"})
    request = p.compliance_request.model_copy(update={"rule_pack_config": other})
    with pytest.raises(ComplianceTraceError, match="no basis is approved"):
        compliance_trace_drafts(request, p.compliance_kernel, prefix="/compliance_results",
                                ttce_prefix="/analyzer_output/transport_estimates")
