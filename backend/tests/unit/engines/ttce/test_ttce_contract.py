"""TTCE contract path: request, trace mapper, and `TtceResult` (contracts §4.3, §4.4, §8.3; TT, TC, TQ rules).

The kernel is unchanged: every value must come through the contract path
exactly as the kernel computes it. Requests are lifted from the existing kernel
test requests (TF-1 V1 to V14 and the unit networks) with one reference per input.
"""

import copy
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError

from app.engines.ttce.boundary import run_ttce_request, to_kernel_request
from app.engines.ttce.estimate import TtcePreconditionViolated, _Estimate, _TtceResult
from app.engines.ttce.inputs import UNKNOWN, _CapacityThreshold, _Element, _Shipment, _TtceRequest, _WeatherDelay
from app.models.common import ChargeBasis, LegMode, ModeClass, Source, parse_json_pointer
from app.models.output_layout import alternative, get_at
from app.models.traces import trace_id_for
from app.models.transport import TransportEstimate, TtceResult
from app.models.ttce_request import TtceRequest
from app.traces.builder import Trace
from app.traces.positions import validate_run_trace
from tests.regression.test_tf1_variants import _variant
from tests.regression.tf1_network import tf1_v1_request
from tests.unit.engines.ttce.builders import (
    PACKAGING,
    closure,
    item,
    leg,
    profile,
    quote,
    request,
    restriction,
    weather,
)
from tests.unit.engines.ttce.contract_builders import contract_run, lift

COND = "when_disruption_active:S-AB"
CASES: dict[str, _TtceRequest] = {
    **{name: _variant(name) for name in ("V1", "V2", "V3", "V4", "V5", "V8", "V9", "V10", "V11", "V12", "V13")},
    "V14": replace(tf1_v1_request(), destination_node="DEST-2", route_profiles=(), current_plan_profile_id=None),
    "back-to-back closures": request(disruptions=(closure("S-AB", 1, 2, "D-1"), closure("S-AB", 3, 1, "D-2"))),
    "travel by TT-00": request(profiles=(profile(legs=(leg(travel_hours=None, distance_km=1000, planning_speed_kmh=60),)),)),
    "missing travel": request(profiles=(profile(legs=(leg(travel_hours=None),)),)),
    "not estimable": request(elements=(_Element("S-AB", capacity_delay_table=(
        _CapacityThreshold(0, 0), _CapacityThreshold(40, "not_estimable"))),), disruptions=(restriction("S-AB", 1, 5, 50),)),
    "capacity": request(elements=(_Element("S-AB", capacity_delay_table=(
        _CapacityThreshold(0, 0), _CapacityThreshold(40, 12))),), disruptions=(restriction("S-AB", 1, 5, 50),)),
    "weather": request(elements=(_Element("A", weather_delay_table=(_WeatherDelay(LegMode.ROAD, "severe_storm", 6),)),),
                       weather_conditions=(weather("A", 1, 2),)),
    "weather not modelled": request(elements=(_Element("A", weather_delay_table=()),), weather_conditions=(weather("A", 1, 2),)),
    "unknown rate": request(profiles=(profile(legs=(leg(cost_items=(item("f", UNKNOWN),)),)),)),
    "percentage": request(profiles=(profile(legs=(leg(cost_items=(
        item("f", 1000), item("s", 1500, charge_basis=ChargeBasis.PCT_OF, pct_of_codes=("f",)))),)),)),
    "conditional": request(profiles=(profile(legs=(leg(cost_items=(item("x", 100, condition=COND),)),)),),
                           disruptions=(closure("S-AB", 1, 2, "D-1"),)),
    "conditional not applied": request(profiles=(profile(legs=(leg(cost_items=(item("x", 100, condition=COND),)),)),)),
    "unknown quantity": request(shipment=_Shipment(UNKNOWN, PACKAGING)),
    "unknown packaging": request(shipment=_Shipment(1000, UNKNOWN)),
    "quote with transit": request(quotes=(quote(quoted_transit_hours=30),)),
    "quote cost only": request(quotes=(quote(),)),
    "quote expired": request(quotes=(quote(validity=(5, 10), quoted_transit_hours=30),)),
    "quote validity unknown": request(quotes=(quote(validity=UNKNOWN),)),
    "excluded profile": request(excluded_profile_ids=("P-1",)),
    "current plan": request(current_plan_profile_id="P-1"),
    "unknown change fee": request(profiles=(profile(change_fee=UNKNOWN),)),
    "unknown mid-route": request(profiles=(profile(legs=(
        leg("A", "B"), leg("B", "C", cost_items=(item("y", 5, condition="when_disruption_active:B"),)),
        leg("C", "D", cost_items=(item("z", 7, condition="when_disruption_active:C"),)))),),
        disruptions=(closure("B", 1, UNKNOWN, "D-B"),)),
}


def run(name: str, sources: dict[str, Source] | None = None) -> tuple[TtceRequest, _TtceResult, Trace, TtceResult]:
    req = lift(CASES[name], sources)
    result, trace, out = contract_run(req)
    return req, result, trace, out


def document(out: TtceResult) -> dict[str, Any]:
    return {"analyzer_output": {"transport_estimates": out.model_dump(mode="json")}}


def raw_refs(trace: Trace, pointer: str) -> set[tuple[str, str, str | None]]:
    found: set[tuple[str, str, str | None]] = set()
    for item_ in trace.entry(pointer).inputs:
        if item_.ref.kind == "run_output":
            found |= raw_refs(trace, item_.ref.path or "")
        else:
            found.add((item_.ref.kind, item_.ref.id, item_.ref.path))
    return found


# --- The contract request is lossless, and every value is the kernel's ------------------------------------


@pytest.mark.parametrize("name", sorted(CASES))
def test_lifted_request_converts_back_exactly(name: str) -> None:
    assert to_kernel_request(lift(CASES[name])) == CASES[name]


def kernel_view(e: _Estimate) -> dict[str, Any]:
    return {"transit": (e.total_transit_hours, e.arrival_day, e.arrival_hour_offset), "status": e.status,
            "legs": [(lg.start_hour, lg.end_hour, lg.travel_hours, [a.hours for a in lg.adjustments]) for lg in e.legs],
            "tcu": dict(e.tcu_usage or ()), "cost": None if e.cost is None else (
                e.cost.total, e.cost.currency, [(ln.code, ln.applied, ln.amount) for ln in e.cost.items]),
            "quote": None if e.quote_usage is None else (e.quote_usage.outcome, list(e.quote_usage.replaced))}


def contract_view(e: TransportEstimate) -> dict[str, Any]:
    def money(value: Any) -> Any:
        return None if value is None else value.amount_minor
    by_sequence = [sorted((a.sequence, a.hours.value) for members in lg.adjustments.values() for a in members.values())
                   for lg in e.legs]
    return {"transit": (e.total_transit_hours.value, e.arrival_day.value, e.arrival_hour_offset.value), "status": e.status,
            "legs": [(lg.start_hour, lg.end_hour.value, lg.travel_hours.value, [h for _, h in seq])
                     for lg, seq in zip(e.legs, by_sequence, strict=True)],
            "tcu": {k: v.value for k, v in e.tcu_usage.items() if v.value is not None},
            "cost": None if e.cost is None else (money(e.cost.total.value), e.cost.currency,
                                                 [(ln.code, ln.applied, money(ln.amount.value)) for ln in e.cost.items]),
            "quote": None if e.quote_usage is None else (e.quote_usage.outcome, e.quote_usage.replaced)}


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_value_is_the_kernels(name: str) -> None:
    _, result, _, out = run(name)
    assert list(out.alternatives) == [e.profile_id for e in result.alternatives]
    for e in result.alternatives:
        assert contract_view(out.alternatives[e.profile_id]) == kernel_view(e), e.profile_id
    assert list(out.unavailable_modes) == [m.mode_class for m in result.unavailable_modes]


@pytest.mark.parametrize("name", sorted(CASES))
def test_outputs_and_trace_agree(name: str) -> None:
    _, _, trace, out = run(name)
    assert validate_run_trace(document(out), trace) == []


def test_tf1_v1_golden_values() -> None:
    _, _, _, out = run("V1")
    golden = {"ALT-AIR": (90, 5, 1367500), "ALT-SEAAIR": (430, 19, 1060000), "ALT-RAIL": (552, 24, 640000),
              "ALT-CAPE": (864, 37, 516000), "ALT-SUEZ": (888, 38, 450000)}
    for pid, (t, a, cost) in golden.items():
        e = out.alternatives[pid]
        assert e.cost is not None and e.cost.total.value is not None
        assert (e.total_transit_hours.value, e.arrival_day.value, e.cost.total.value.amount_minor) == (t, a, cost)
    assert list(out.unavailable_modes) == [ModeClass.ROAD]
    assert out.versions.model_dump() == {"ttce_time_version": "ttce-time-v1", "ttce_cost_version": "ttce-cost-v1",
                                         "ttce_quote_version": "ttce-quote-v1"}


def test_v13_change_fee_moves_with_the_current_plan() -> None:
    _, _, _, out = run("V13")
    totals = {pid: out.alternatives[pid].cost.total.value.amount_minor for pid in ("ALT-CAPE", "ALT-SUEZ")}  # type: ignore[union-attr]
    assert totals == {"ALT-CAPE": 496000, "ALT-SUEZ": 470000}


def test_v14_every_mode_is_unavailable() -> None:
    _, _, trace, out = run("V14")
    assert out.alternatives == {} and list(out.unavailable_modes) == list(ModeClass) and trace.entries == ()


# --- Rules and versions -----------------------------------------------------------------------------------


def test_each_rule_family_carries_its_version() -> None:
    entries = run("V11")[2].entries + run("travel by TT-00")[2].entries
    versions = {e.rule_id[:2]: set() for e in entries}  # type: dict[str, set[str]]
    for e in entries:
        versions[e.rule_id[:2]].add(e.rule_version)
    assert versions == {"TT": {"ttce-time-v1"}, "TC": {"ttce-cost-v1"}, "TQ": {"ttce-quote-v1"}}


# --- Repeated waits (T-4c) and pointer stability --------------------------------------------------------------


def test_back_to_back_closures_stay_separate_in_order() -> None:
    _, _, trace, out = run("back-to-back closures")
    (lg,) = out.alternatives["P-1"].legs
    waits = lg.adjustments["TT-01"]
    assert [(cause, a.sequence, a.hours.value) for cause, a in waits.items()] == [("D-1", 0, 48), ("D-2", 1, 24)]
    first, second = (alternative("P-1", "legs", 0, "adjustments", "TT-01", d, "hours") for d in ("D-1", "D-2"))
    assert waits["D-1"].hours.trace_id != waits["D-2"].hours.trace_id
    assert first in {i.ref.path for i in trace.entry(second).inputs}  # the second wait starts where the first ends
    assert trace.entry(second).intermediate_values == {"starts_at_hour": 48}


def test_a_new_closure_keeps_other_waits_pointers_and_trace_ids() -> None:
    _, _, _, one = run("back-to-back closures")
    two = contract_run(lift(replace(CASES["back-to-back closures"], disruptions=(
        closure("S-AB", 1, 1, "D-0"),) + CASES["back-to-back closures"].disruptions)))[2]
    before = one.alternatives["P-1"].legs[0].adjustments["TT-01"]
    after = two.alternatives["P-1"].legs[0].adjustments["TT-01"]
    assert set(after) == {"D-0", "D-1", "D-2"}
    assert after["D-2"].hours.trace_id == before["D-2"].hours.trace_id == trace_id_for(
        alternative("P-1", "legs", 0, "adjustments", "TT-01", "D-2", "hours"))


def test_v2_changes_only_suez_trace_ids_and_values() -> None:
    v1, v2 = run("V1")[3], run("V2")[3]
    for pid in ("ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR"):
        assert v1.alternatives[pid].total_transit_hours == v2.alternatives[pid].total_transit_hours
    assert v1.alternatives["ALT-SUEZ"].total_transit_hours.value != v2.alternatives["ALT-SUEZ"].total_transit_hours.value


def test_duplicate_disruption_ids_are_a_precondition_violation() -> None:
    with pytest.raises(TtcePreconditionViolated, match="duplicate disruption IDs"):
        run_ttce_request(lift(request(disruptions=(closure("S-AB", 1, 2, "D-1"), closure("A", 3, 1, "D-1")))))


# --- Per-output inputs --------------------------------------------------------------------------------------------


def test_an_unrelated_closures_window_is_not_read_but_its_element_is() -> None:
    _, _, trace, _ = run("V1")
    air_end = raw_refs(trace, alternative("ALT-AIR", "legs", 0, "end_hour"))
    assert ("fact", "DIS-RED-SEA", "/element_id") in air_end  # the closure filter reads every element
    assert ("fact", "DIS-RED-SEA", "/start_day") not in air_end
    suez = raw_refs(trace, alternative("ALT-SUEZ", "total_transit_hours"))
    assert {("fact", "DIS-RED-SEA", "/start_day"), ("fact", "DIS-RED-SEA", "/duration_days")} <= suez


def test_capacity_and_weather_steps_read_their_tables() -> None:
    _, _, trace, _ = run("capacity")
    (cap,) = [e for e in trace.entries if e.rule_id == "TT-02"]
    assert ("profile_parameter", "S-AB", "/capacity_delay_table") in raw_refs(trace, cap.output_ref)
    assert any(i.ref.path == "/capacity_pct" for i in cap.inputs)
    _, _, trace, out = run("weather not modelled")
    end = raw_refs(trace, alternative("P-1", "legs", 0, "end_hour"))
    assert {("fact", "weather-0", "/condition_code"), ("profile_parameter", "A", "/weather_delay_table")} <= end
    assert out.alternatives["P-1"].not_modelled_notes[0].condition_code == "severe_storm"


def test_travel_derived_by_tt00_is_traced_and_given_travel_is_an_echo() -> None:
    _, _, trace, out = run("travel by TT-00")
    travel = out.alternatives["P-1"].legs[0].travel_hours
    assert travel.value == 17 and trace.entry(alternative("P-1", "legs", 0, "travel_hours")).rule_id == "TT-00"
    given = run("V1")[3].alternatives["ALT-AIR"].legs[0].travel_hours
    assert given.trace_id is None and given.supporting_inputs[0].rule_ids == []


def test_change_fee_reads_the_current_plan() -> None:
    _, _, trace, out = run("current plan")
    fee = out.alternatives["P-1"].cost.items[-1]  # type: ignore[union-attr]
    entry = trace.entry(alternative("P-1", "cost", "items", 0, "applied"))
    assert (fee.code, fee.applied, entry.rule_id) == ("change_fee", False, "TC-04")
    assert ("fact", "f-current_plan", None) in raw_refs(trace, entry.output_ref)
    assert fee.amount.null_meaning == "not_applicable"


def test_conditional_line_reads_the_closure_on_its_element() -> None:
    _, _, trace, _ = run("conditional")
    applied = raw_refs(trace, alternative("P-1", "cost", "items", 0, "applied"))
    assert {("fact", "D-1", "/start_day"), ("fact", "D-1", "/duration_days")} <= applied


def int_inputs(data: Any, path: tuple[Any, ...] = ()) -> list[tuple[tuple[Any, ...], tuple[str, str, str | None]]]:
    """(JSON location, ref) of every InputValue holding an integer."""
    found = []
    if isinstance(data, dict):
        if {"value", "ref", "basis", "source"} <= set(data) and type(data["value"]) is int:
            ref = data["ref"]
            found.append(((*path, "value"), (ref["kind"], ref["id"], ref["path"])))
        for key, value in data.items():
            found += int_inputs(value, (*path, key))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            found += int_inputs(value, (*path, index))
    return found


def comparable(value: Any) -> Any:
    return value.get("value") if isinstance(value, dict) and "trace_id" in value else value


@pytest.mark.parametrize("name", ["V1", "V4", "V5", "V8", "V11", "capacity", "conditional", "percentage",
                                  "unknown mid-route"])
def test_inputs_an_output_does_not_list_never_change_it(name: str) -> None:
    # Exclusion sensitivity (spec §15.3): changing an integer input outside an output's reads cannot change it.
    req, _, trace, out = run(name)
    data, base = req.model_dump(mode="json"), document(out)
    for location, ref in int_inputs(data):
        changed = copy.deepcopy(data)
        node = changed
        for key in location[:-1]:
            node = node[key]
        node["value"] += 1
        try:
            other = document(contract_run(TtceRequest.model_validate(changed))[2])
        except (ValidationError, TtcePreconditionViolated):
            continue
        for entry in trace.entries:
            if ref not in raw_refs(trace, entry.output_ref):
                tokens = parse_json_pointer(entry.output_ref)
                assert comparable(get_at(other, tokens)) == comparable(get_at(base, tokens)), (entry.output_ref, ref)


# --- Sources ------------------------------------------------------------------------------------------------------


def test_simulated_network_with_user_scenario_values() -> None:
    user = {name: Source.USER_INPUT for name in ("f-ready_day", "f-current_node", "f-destination_node", "f-current_plan",
                                                 "f-mode_selection", "f-excluded_profiles", "f-shipment")}
    _, _, trace, out = run("V1", user)
    air = out.alternatives["ALT-AIR"]
    assert air.total_transit_hours.source == Source.SIMULATED  # simulated legs
    assert trace.entry(alternative("ALT-AIR", "cost", "charge_quantities", "pallets")).source == Source.USER_INPUT
    assert air.cost.total.source == Source.SIMULATED and air.source == Source.SIMULATED  # type: ignore[union-attr]


def test_user_quote_values_are_user_input_but_arrival_mixes_in_the_simulated_ready_day() -> None:
    _, _, _, out = run("V11", {"Q-RAIL": Source.USER_INPUT})
    rail = out.alternatives["ALT-RAIL"]
    assert rail.cost is not None
    assert (rail.total_transit_hours.basis, rail.total_transit_hours.source) == ("user_provided", Source.USER_INPUT)
    assert (rail.cost.total.basis, rail.cost.total.source) == ("user_provided", Source.USER_INPUT)
    assert rail.arrival_day.source == Source.SIMULATED  # TT-09 also reads the simulated ready day
    _, _, _, all_user = run("V11", {"Q-RAIL": Source.USER_INPUT, "f-ready_day": Source.USER_INPUT})
    assert all_user.alternatives["ALT-RAIL"].arrival_day.source == Source.USER_INPUT


def test_excluded_values_take_the_source_of_their_cause() -> None:
    _, _, _, out = run("V12", {"f-mode_selection": Source.USER_INPUT})
    air = out.alternatives["ALT-AIR"]
    assert air.arrival_day.null_meaning == "not_applicable" and air.cost is None and air.legs == []
    assert air.arrival_day.source == Source.SIMULATED  # it also reads the simulated profile's mode class
    _, _, _, by_id = run("excluded profile", {"f-excluded_profiles": Source.USER_INPUT})
    assert by_id.alternatives["P-1"].arrival_day.source == Source.USER_INPUT


# --- Quotes (TQ-01 to TQ-03, Q-1) -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "rule", "replaced", "legs", "quote_id"), [
    ("quote with transit", "TQ-01", ["cost", "transit"], 0, "Q-1"),
    ("quote cost only", "TQ-01", ["cost"], 1, "Q-1"),
    ("quote expired", "TQ-02", [], 1, None),
    ("quote validity unknown", "TQ-03", ["cost"], 1, "Q-1"),
])
def test_quote_outcomes(name: str, rule: str, replaced: list[str], legs: int, quote_id: str | None) -> None:
    _, _, trace, out = run(name)
    e = out.alternatives["P-1"]
    assert e.quote_usage is not None and e.cost is not None
    assert (trace.entry(alternative("P-1", "quote_usage")).rule_id, e.quote_usage.replaced) == (rule, replaced)
    assert (len(e.legs), e.cost.quote_id, e.tt_rules_applied) == (legs, quote_id, "transit" not in replaced)
    assert (e.cost.items == []) == (quote_id is not None)
    if "transit" in replaced:
        tcu = e.tcu_usage["TCU-1"]
        assert (tcu.trace_id, tcu.basis) == (None, "unknown") and tcu.supporting_inputs  # a placeholder naming the quote


# --- Unknown and not applicable -------------------------------------------------------------------------------------


def test_v4_unknown_duration_makes_transit_unknown_with_the_closure_as_cause() -> None:
    _, _, trace, out = run("V4")
    suez = out.alternatives["ALT-SUEZ"]
    assert (suez.status, suez.arrival_day.basis, suez.cost.total.value.amount_minor) == (  # type: ignore[union-attr]
        "transit_unknown", "unknown", 450000)
    assert suez.total_transit_hours.unknown_reason and "unknown duration" in suez.total_transit_hours.unknown_reason
    entry = trace.entry(alternative("ALT-SUEZ", "total_transit_hours"))
    assert entry.intermediate_values["unknown_at_rule"] == "TT-01"
    assert ("fact", "DIS-RED-SEA", "/duration_days") in raw_refs(trace, entry.output_ref)
    assert all(v.basis == "unknown" and v.trace_id is not None for v in suez.tcu_usage.values())


def test_line_on_an_unreached_leg_is_unknown_and_reads_the_failure() -> None:
    # The closure on B has started with an unknown duration, so transit stops at leg 1's arrival (TT-05).
    _, _, trace, out = run("unknown mid-route")
    e = out.alternatives["P-1"]
    assert trace.entry(alternative("P-1", "total_transit_hours")).intermediate_values["unknown_at_rule"] == "TT-05"
    lines = e.cost.items  # type: ignore[union-attr]
    assert [(ln.code, ln.applied) for ln in lines] == [("y", None), ("z", None), ("change_fee", True)]
    assert lines[0].amount.basis == "unknown" and lines[0].amount.trace_id is None  # a placeholder
    for index in (0, 1):
        applied = trace.entry(alternative("P-1", "cost", "items", index, "applied"))
        assert alternative("P-1", "total_transit_hours") in {i.ref.path for i in applied.inputs}


def test_unknown_quantity_leaves_per_shipment_lines_known() -> None:
    _, _, _, out = run("unknown quantity")
    cost = out.alternatives["P-1"].cost
    assert cost is not None and cost.charge_quantities is not None
    assert (cost.charge_quantities.pallets.basis, cost.charge_quantities.shipments.value) == ("unknown", 1)
    assert cost.total.basis == "unknown"


def test_d3_a_route_plan_without_its_shipment_is_refused() -> None:
    data = lift(request()).model_dump(mode="json")
    del data["shipment"]
    with pytest.raises(ValidationError):
        TtceRequest.model_validate(data)
    with pytest.raises(ValidationError):
        TtceRequest.model_validate({**data, "shipment": None})


def test_d3_unknown_shipment_gives_unknown_cost_citing_the_fact() -> None:
    unknown = _Shipment(quantity=UNKNOWN, packaging_profile=UNKNOWN)
    contract = lift(request(shipment=unknown))
    _, trace, out = contract_run(contract)
    estimate = out.alternatives["P-1"]
    assert estimate.status.value == "cost_unknown" and estimate.cost is not None
    assert estimate.cost.total.basis == "unknown" and estimate.cost.total.value is None
    pallets = trace.entry(alternative("P-1", "cost", "charge_quantities", "pallets"))
    assert {(i.ref.kind, i.ref.id, i.ref.path, i.value) for i in pallets.inputs} == {
        ("fact", "f-shipment", "/quantity", "unknown"), ("fact", "f-shipment", "/packaging_profile", "unknown")}
    assert pallets.source == contract.shipment.quantity.source  # the fact's own source, never invented


# --- Request and output models ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("location", "value"), [
    (("ready_day", "value"), "unknown"), (("mode_selection", "value"), "unknown"),
    (("route_profiles", 0, "legs", 0, "travel_hours", "value"), "unknown"),
    (("route_profiles", 0, "ref", "path"), "/legs"), (("disruptions", 0, "capacity_pct"), None),
])
def test_invalid_requests_are_rejected(location: tuple[Any, ...], value: Any) -> None:
    data = lift(CASES["capacity"]).model_dump(mode="json")
    node = data
    for key in location[:-1]:
        node = node[key]
    node[location[-1]] = value
    with pytest.raises(ValidationError):
        TtceRequest.model_validate(data)


def tampered(name: str, pid: str, change: Any) -> dict[str, Any]:
    data = run(name)[3].alternatives[pid].model_dump(mode="json")
    change(data)
    return data


@pytest.mark.parametrize(("name", "pid", "change"), [
    ("V1", "ALT-AIR", lambda d: d.update(status="transit_unknown")),
    ("V1", "ALT-AIR", lambda d: d.update(cost=None)),
    ("V1", "ALT-AIR", lambda d: d["legs"][0].update(leg_index=2)),
    ("V1", "ALT-AIR", lambda d: d.update(source="trace_workflow")),
    ("back-to-back closures", "P-1", lambda d: d["legs"][0]["adjustments"]["TT-01"]["D-2"].update(sequence=0)),
    ("back-to-back closures", "P-1", lambda d: d["legs"][0]["adjustments"]["TT-01"].pop("D-1")),
    ("capacity", "P-1", lambda d: d["legs"][0]["adjustments"]["TT-02"].update(
        {"X": d["legs"][0]["adjustments"]["TT-02"][next(iter(d["legs"][0]["adjustments"]["TT-02"]))]})),
    ("quote cost only", "P-1", lambda d: d["cost"].update(quote_id=None)),
    ("quote cost only", "P-1", lambda d: d["quote_usage"].update(replaced=["transit"])),
    ("quote expired", "P-1", lambda d: d["quote_usage"].update(replaced=["cost"])),
    ("current plan", "P-1", lambda d: d["cost"]["items"][-1].update(not_applied_reason=None)),
    ("V12", "ALT-AIR", lambda d: d.update(cost=d["cost"])),
])
def test_inconsistent_estimates_are_rejected(name: str, pid: str, change: Any) -> None:
    data = tampered(name, pid, change)
    if name == "V12":  # an excluded estimate given transit values
        data["arrival_day"] = run("V1")[3].alternatives["ALT-AIR"].arrival_day.model_dump(mode="json")
    with pytest.raises(ValidationError):
        TransportEstimate.model_validate(data)


def test_results_round_trip_and_are_frozen() -> None:
    out = run("V11")[3]
    assert TtceResult.model_validate_json(out.model_dump_json()) == out
    with pytest.raises(ValidationError):
        out.alternatives["ALT-RAIL"].status = "excluded"  # type: ignore[misc]
    data = out.model_dump(mode="json")
    data["alternatives"]["ALT-X"] = data["alternatives"].pop("ALT-RAIL")
    with pytest.raises(ValidationError, match="keyed by profile_id"):
        TtceResult.model_validate(data)
