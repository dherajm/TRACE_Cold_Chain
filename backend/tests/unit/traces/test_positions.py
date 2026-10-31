"""Run-trace validation by position class (FR-TRC-04; T-2, T-3, T-4, T-4b, AC-1, Q-1, T-4c).

A small synthetic RunOutputs document with one alternative, its baseline, and one
candidate. Values are generic; only the structure and provenance are checked.
"""

import copy
from typing import Any

import pytest

from app.models.common import Basis, Source
from app.models.output_layout import alternative as alt, baseline_impact, candidate, candidate_impact
from app.models.provenance import InputRef, SupportingInput
from app.models.traces import TraceDraft, run_output_input
from app.traces.builder import Trace, build_trace, echo_value, placeholder_value, traced_value
from app.traces.positions import validate_run_trace
from app.traces.registry import compose_rule_versions
from tests.unit.traces.test_registry import ALL_TABLES, versions

REGISTRY = compose_rule_versions(ALL_TABLES, versions=versions())
SOURCES = {("fact", "f-1"): Source.USER_INPUT, ("profile_parameter", "P-1"): Source.SIMULATED}
VERSION = {"TT": "ttce-time-v1", "TC": "ttce-cost-v1", "TQ": "ttce-quote-v1", "CL": "clock-v1", "RE": "recovery-planner-v1",
           "CM": "compliance-engine-v1"}
CLOCK = [("horizon", "CLK-01", True), ("projection", "CLK-01", True), ("ignored_receipts", "CLK-01", True),
         ("days_of_cover", "CLK-02", False), ("breach_day", "CLK-03", False), ("stockout_day", "CLK-04", False),
         ("last_fully_covered_day", "CLK-05", False), ("uncovered_days", "CLK-06", False),
         ("total_unmet_demand", "CLK-06", False), ("min_end_of_day_inventory", "CLK-06", False),
         ("extra_to_avoid_stockout/quantity", "CLK-07", False), ("extra_to_avoid_stockout/needed_by_day", "CLK-07", False),
         ("prevents_stockout", "CLK-07", True), ("extra_to_maintain_safety_stock/quantity", "CLK-08", False),
         ("extra_to_maintain_safety_stock/needed_by_day", "CLK-08", False), ("maintains_safety_stock", "CLK-08", True)]
PROFILE = SupportingInput(ref=InputRef(kind="profile_parameter", id="P-1", path="/legs/0/travel_hours"),
                          basis=Basis.SIMULATED, value=88, rule_ids=[])


def fact(rule: str) -> SupportingInput:
    return SupportingInput(ref=InputRef(kind="fact", id="f-1", path=None), basis=Basis.USER_PROVIDED, value=1, rule_ids=[rule])


def upstream(pointer: str, rule: str) -> SupportingInput:
    return run_output_input(pointer, basis=Basis.DERIVED, value=1, rule_ids=[rule])


def d(pointer: str, rule: str, inputs: list[SupportingInput], **intermediate: Any) -> TraceDraft:
    return TraceDraft(output_ref=pointer, rule_id=rule, rule_version=VERSION[rule[:2]], inputs=inputs,
                      intermediate_values=intermediate)


def clock_drafts(at: Any) -> list[TraceDraft]:
    return [d(at(*field.split("/")), rule, [fact(rule)] if rule == "CLK-01" else [upstream(at("projection"), rule)])
            for field, rule, _ in CLOCK]


def drafts() -> list[TraceDraft]:
    leg = ("legs", 0)
    out = [
        d(alt("A", *leg, "adjustments", "TT-01", "D-1", "hours"), "TT-01", [fact("TT-01")]),
        d(alt("A", *leg, "adjustments", "TT-01", "D-2", "hours"), "TT-01", [fact("TT-01")]),
        d(alt("A", *leg, "end_hour"), "TT-07", [upstream(alt("A", *leg, "adjustments", "TT-01", "D-1", "hours"), "TT-07"),
                                                upstream(alt("A", *leg, "adjustments", "TT-01", "D-2", "hours"), "TT-07"),
                                                PROFILE], start_hour=0, duration_hours=164, handling_hours=4),
        d(alt("A", "total_transit_hours"), "TT-08", [upstream(alt("A", *leg, "end_hour"), "TT-08")]),
        d(alt("A", "arrival_day"), "TT-09", [upstream(alt("A", "total_transit_hours"), "TT-09")]),
        d(alt("A", "arrival_hour_offset"), "TT-09", [upstream(alt("A", "total_transit_hours"), "TT-09")]),
        d(alt("A", "tcu_usage", "TCU-1"), "TT-10", [upstream(alt("A", *leg, "end_hour"), "TT-10")]),
        *(d(alt("A", "cost", "charge_quantities", name), "TC-01", [fact("TC-01")])
          for name in ("pallets", "gross_kg", "containers", "shipments")),
        d(alt("A", "cost", "items", 1, "applied"), "TC-03", [fact("TC-03")]),
        *(d(alt("A", "cost", "items", i, "amount"), "TC-02", [upstream(alt("A", "cost", "charge_quantities", "pallets"), "TC-02")])
          for i in (0, 1)),
        d(alt("A", "cost", "total"), "TC-05", [upstream(alt("A", "cost", "items", i, "amount"), "TC-05") for i in (0, 1)],
          currency="EUR"),
        *clock_drafts(baseline_impact),
        *clock_drafts(lambda *rest: candidate_impact("A", *rest)),
        d(candidate("A", "ranking_key_values", "k1_prevents_stockout"), "REC-RANK-01",
          [upstream(candidate_impact("A", "prevents_stockout"), "REC-RANK-01")]),
        d(candidate("A", "rank"), "REC-RANK-07", [upstream(candidate("A", "ranking_key_values", "k1_prevents_stockout"), "REC-RANK-07")]),
        d("/compliance_results/A/compliant", "CMP-AGG-01", [upstream(alt("A", "tcu_usage", "TCU-1"), "CMP-AGG-01")]),
        d("/recommended_candidate_id", "REC-SELECT-01", [upstream(candidate("A", "rank"), "REC-SELECT-01"),
                                                         upstream("/compliance_results/A/compliant", "REC-SELECT-01")]),
    ]
    return out


def tv(trace: Trace, pointer: str, value: Any = 1) -> dict[str, Any]:
    return traced_value(trace, pointer, value, unit=None, basis=Basis.DERIVED).model_dump(mode="json")


def impact(trace: Trace, at: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"receipt_timing": "start_of_day", "clock_conventions_version": "clock-v1", "source": "user_input"}
    for field, _, plain in CLOCK:
        *parents, leaf = field.split("/")
        node = result
        for parent in parents:
            node = node.setdefault(parent, {})
        node[leaf] = True if plain else tv(trace, at(*field.split("/")))
    return result


def document_of(trace: Trace) -> dict[str, Any]:
    leg = ("legs", 0)
    rate = {"value": 100, "basis": "simulated", "source": "simulated", "ref": PROFILE.ref.model_dump(mode="json"),
            "supporting_inputs": [], "assumption_kind": None, "rationale": None, "evidence_ids": []}
    travel = echo_value(PROFILE.ref, value=88, unit="hours", basis=Basis.SIMULATED, source=Source.SIMULATED)
    cand = impact(trace, lambda *rest: candidate_impact("A", *rest))
    return {
        "analyzer_output": {
            "transport_estimates": {"alternatives": {"A": {
                "profile_id": "A", "is_current_plan": True, "status": "estimated",
                "legs": [{"leg_index": 1, "adjustments": {"TT-01": {
                    "D-1": {"sequence": 0, "element_id": "S-AB", "disruption_id": "D-1", "condition_code": None,
                            "hours": tv(trace, alt("A", *leg, "adjustments", "TT-01", "D-1", "hours"), 48)},
                    "D-2": {"sequence": 1, "element_id": "S-AB", "disruption_id": "D-2", "condition_code": None,
                            "hours": tv(trace, alt("A", *leg, "adjustments", "TT-01", "D-2", "hours"), 24)}}},
                    "travel_hours": travel.model_dump(mode="json"), "end_hour": tv(trace, alt("A", *leg, "end_hour"), 164),
                    "start_hour": 0, "duration_hours": 164, "handling_hours": 4}],
                "total_transit_hours": tv(trace, alt("A", "total_transit_hours"), 164),
                "arrival_day": tv(trace, alt("A", "arrival_day"), 8),
                "arrival_hour_offset": tv(trace, alt("A", "arrival_hour_offset"), 164),
                "tcu_usage": {"TCU-1": tv(trace, alt("A", "tcu_usage", "TCU-1"), 164)},
                "cost": {
                    "currency": "EUR",
                    "charge_quantities": {name: tv(trace, alt("A", "cost", "charge_quantities", name))
                                          for name in ("pallets", "gross_kg", "containers", "shipments")},
                    "items": [
                        {"code": "freight", "category": "freight", "charge_basis": "per_pallet", "condition": "always",
                         "charge_quantity": tv(trace, alt("A", "cost", "charge_quantities", "pallets")), "rate": rate,
                         "applied": True, "amount": tv(trace, alt("A", "cost", "items", 0, "amount"))},
                        {"code": "surcharge", "category": "surcharge", "charge_basis": "per_shipment",
                         "condition": "when_disruption_active:S-AB",
                         "charge_quantity": tv(trace, alt("A", "cost", "charge_quantities", "shipments")), "rate": rate,
                         "applied": True, "amount": tv(trace, alt("A", "cost", "items", 1, "amount"))},
                    ],
                    "total": tv(trace, alt("A", "cost", "total")), "quote_id": None},
                "quote_usage": None,
            }}},
            "baseline_arrival": tv(trace, alt("A", "arrival_day"), 8),
            "baseline_impact": impact(trace, baseline_impact),
            "recovery": {"candidates": {"A": {
                "candidate_id": "A", "evaluable": True,
                "arrival_day": tv(trace, alt("A", "arrival_day"), 8), "cost": tv(trace, alt("A", "cost", "total")),
                "inventory_impact": cand, "prevents_stockout": True, "maintains_safety_stock": True,
                "resulting_breach_day": tv(trace, candidate_impact("A", "breach_day")),
                "resulting_stockout_day": tv(trace, candidate_impact("A", "stockout_day")),
                "resulting_total_unmet_demand": tv(trace, candidate_impact("A", "total_unmet_demand")),
                "ranking_key_values": {"k1_prevents_stockout": True}, "rank": 1}}},
        },
        "compliance_results": {"A": {"candidate_id": "A", "compliant": True}},
        "recommended_candidate_id": "A",
    }


@pytest.fixture
def run() -> tuple[dict[str, Any], Trace]:
    trace = build_trace(drafts(), rule_versions=REGISTRY, input_sources=SOURCES)
    return document_of(trace), trace


def gaps(document: dict[str, Any], trace: Trace) -> list[tuple[str, str]]:
    return [(gap.output_ref, gap.reason) for gap in validate_run_trace(document, trace)]


def test_consistent_outputs_and_trace_have_no_gaps(run: tuple[dict[str, Any], Trace]) -> None:
    assert gaps(*run) == []


def test_two_waits_of_one_rule_stay_individually_traced(run: tuple[dict[str, Any], Trace]) -> None:
    # EC-TTC-02 shape (T-4c): both TT-01 waits keep their own trace entries.
    document, trace = run
    waits = document["analyzer_output"]["transport_estimates"]["alternatives"]["A"]["legs"][0]["adjustments"]["TT-01"]
    assert waits["D-1"]["hours"]["trace_id"] != waits["D-2"]["hours"]["trace_id"]


def test_traced_value_must_carry_its_entrys_provenance(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    document["analyzer_output"]["transport_estimates"]["alternatives"]["A"]["arrival_day"]["source"] = "user_input"
    differs = f"the alias differs from {alt('A', 'arrival_day')!r}"
    assert gaps(document, trace) == [  # its aliases no longer equal it either
        ("/analyzer_output/baseline_arrival", differs), (candidate("A", "arrival_day"), differs),
        (alt("A", "arrival_day"), "the value's source differs from its entry's")]


def test_alias_must_equal_its_target(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    document["analyzer_output"]["recovery"]["candidates"]["A"]["arrival_day"]["value"] = 9
    assert gaps(document, trace) == [(candidate("A", "arrival_day"), f"the alias differs from {alt('A', 'arrival_day')!r}")]


def test_plain_alias_must_equal_its_target(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    document["analyzer_output"]["recovery"]["candidates"]["A"]["prevents_stockout"] = False
    assert gaps(document, trace) == [(candidate("A", "prevents_stockout"),
                                      f"the alias differs from {candidate_impact('A', 'prevents_stockout')!r}")]


def test_charge_quantity_aliases_the_quantity_its_charge_basis_names(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    item = document["analyzer_output"]["transport_estimates"]["alternatives"]["A"]["cost"]["items"][0]
    item["charge_quantity"] = tv(trace, alt("A", "cost", "charge_quantities", "containers"))
    assert gaps(document, trace) == [(alt("A", "cost", "items", 0, "charge_quantity"),
                                      f"the alias does not carry the trace ID of {alt('A', 'cost', 'charge_quantities', 'pallets')!r}")]


def test_echo_is_valid_where_allowed_and_rejected_elsewhere(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    estimate = document["analyzer_output"]["transport_estimates"]["alternatives"]["A"]
    estimate["legs"][0]["end_hour"] = copy.deepcopy(estimate["legs"][0]["travel_hours"])
    assert (alt("A", "legs", 0, "end_hour"), "the value does not carry its entry's trace ID") in gaps(document, trace)


def test_echo_must_apply_no_rule(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    travel = document["analyzer_output"]["transport_estimates"]["alternatives"]["A"]["legs"][0]["travel_hours"]
    travel["supporting_inputs"][0]["rule_ids"] = ["TT-04"]
    assert gaps(document, trace) == [(alt("A", "legs", 0, "travel_hours"), "an echo reads one record input and applies no rule")]


def test_baseline_arrival_may_echo_a_fact_when_there_is_no_route_plan(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    echo = echo_value(InputRef(kind="fact", id="f-arrival", path=None), value=12, unit="day",
                      basis=Basis.USER_PROVIDED, source=Source.USER_INPUT)
    document["analyzer_output"]["baseline_arrival"] = echo.model_dump(mode="json")
    assert gaps(document, trace) == []


def test_intermediate_value_must_equal_its_entrys(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    document["analyzer_output"]["transport_estimates"]["alternatives"]["A"]["legs"][0]["duration_hours"] = 160
    assert gaps(document, trace) == [(alt("A", "legs", 0, "duration_hours"),
                                      f"the value differs from intermediate value 'duration_hours' of {alt('A', 'legs', 0, 'end_hour')!r}")]


def test_placeholder_needs_a_cause_and_is_allowed_only_where_listed(run: tuple[dict[str, Any], Trace]) -> None:
    document, trace = run
    cause = [run_output_input(alt("A", "arrival_day"), basis=Basis.DERIVED, value=8, rule_ids=[])]
    unknown = placeholder_value(trace, unit="day", cause=cause, input_sources=SOURCES, unknown_reason="not evaluable")
    document["analyzer_output"]["recovery"]["candidates"]["A"]["resulting_breach_day"] = unknown.model_dump(mode="json")
    assert gaps(document, trace) == []
    without_cause = {**unknown.model_dump(mode="json"), "supporting_inputs": [], "basis_summary": {}}
    document["analyzer_output"]["recovery"]["candidates"]["A"]["resulting_breach_day"] = without_cause
    assert gaps(document, trace) == [(candidate("A", "resulting_breach_day"), "a placeholder must list its cause (D-E2)")]
    document["analyzer_output"]["transport_estimates"]["alternatives"]["A"]["cost"]["total"] = unknown.model_dump(mode="json")
    assert (alt("A", "cost", "total"), "the value does not carry its entry's trace ID") in gaps(document, trace)


def test_conditional_cost_line_needs_its_applied_entry_and_unconditional_does_not(run: tuple[dict[str, Any], Trace]) -> None:
    document, _ = run
    trace = build_trace([x for x in drafts() if x.output_ref != alt("A", "cost", "items", 1, "applied")],
                        rule_versions=REGISTRY, input_sources=SOURCES)
    assert gaps(document, trace) == [(alt("A", "cost", "items", 1, "applied"), "no trace entry produces this position")]


def test_traced_null_needs_its_entry(run: tuple[dict[str, Any], Trace]) -> None:
    # T-4b / R-1: rank null is still REC-RANK-07's result, and a null recommendation is REC-SELECT-01's.
    document, _ = run
    document["analyzer_output"]["recovery"]["candidates"]["A"]["rank"] = None
    document["recommended_candidate_id"] = None
    assert gaps(document, run[1]) == []
    trace = build_trace([x for x in drafts() if x.output_ref != candidate("A", "rank")
                         and x.rule_id != "REC-SELECT-01"], rule_versions=REGISTRY, input_sources=SOURCES)
    assert gaps(document, trace) == [(candidate("A", "rank"), "no trace entry produces this position"),
                                     ("/recommended_candidate_id", "no trace entry produces this position")]


def test_entry_for_an_uncatalogued_position_is_reported(run: tuple[dict[str, Any], Trace]) -> None:
    document, _ = run
    stray = d("/analyzer_output/transport_section_note", "TT-08", [fact("TT-08")])
    trace = build_trace([*drafts(), stray], rule_versions=REGISTRY, input_sources=SOURCES)
    assert gaps(document, trace) == [("/analyzer_output/transport_section_note",
                                      "the trace entry does not produce a catalogued traced position")]


def test_rule_must_produce_its_position() -> None:
    swapped = [d(x.output_ref, "TT-03", list(x.inputs)) if x.output_ref.endswith("/TT-01/D-2/hours") else x for x in drafts()]
    trace = build_trace(swapped, rule_versions=REGISTRY, input_sources=SOURCES)
    document = document_of(trace)
    assert gaps(document, trace) == [(alt("A", "legs", 0, "adjustments", "TT-01", "D-2", "hours"),
                                      "rule 'TT-03' does not produce this position")]
