"""TF-1 variants V2 to V14: TTCE and Recovery Planner parts (spec §11.2; CLAUDE.md §9.3; AC-29 to AC-37, AC-46 to AC-48).

Each variant edits V1 and checks transit, arrival, cost, status, and notes,
and that alternatives the edit should not touch are unchanged; then unmet
demand and ranks. Recommendations and compliance results belong to M5 and the
orchestrator.

Not covered here:
- V6 and V7 change ambient ranges and product excursions, which affect
  compliance only; the TTCE takes no temperature input (spec §9.2).
- V11 with an expired quote: Day numbers start at 1, so a quote cannot have
  expired before analysis Day 1 as the spec words it. The "not used, flagged"
  path (TQ-02) is tested with a window that starts after Day 1 in
  tests/unit/engines/ttce/test_quotes.py. The V11 case waits for a spec fix.
"""

from dataclasses import replace

import pytest

from app.engines.ttce.estimate import _Estimate
from app.engines.ttce.inputs import UNKNOWN, _Disruption, _Quote, _TtceRequest, _WeatherCondition
from app.models.common import Basis, DisruptionKind, EstimateStatus, ModeClass, OptionType
from app.recovery.inputs import _SupplyOption
from tests.regression.tf1_network import estimates, plan, ranks, red_sea_closure, run, tf1_v1_request

ALL = ("ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR", "ALT-SUEZ")


def summary(estimate: _Estimate) -> tuple[object, ...]:
    total = estimate.cost.total if estimate.cost is not None else None
    return (estimate.status, estimate.total_transit_hours, estimate.arrival_day, estimate.tcu_usage, total)


def assert_unchanged(variant: dict[str, _Estimate], *profile_ids: str) -> None:
    v1 = estimates(tf1_v1_request())
    for profile_id in profile_ids:
        assert summary(variant[profile_id]) == summary(v1[profile_id]), profile_id


def transit(estimate: _Estimate) -> tuple[int | None, int | None]:
    return estimate.total_transit_hours, estimate.arrival_day


def total(estimate: _Estimate) -> int | None:
    assert estimate.cost is not None
    return estimate.cost.total


@pytest.mark.parametrize(("days", "hours", "arrival", "wait"), [(10, 792, 34, 168), (14, 888, 38, 264), (30, 1272, 54, 648)])
def test_v2_v3_closure_duration_moves_only_suez(days: int, hours: int, arrival: int, wait: int) -> None:
    result = estimates(replace(tf1_v1_request(), disruptions=(red_sea_closure(days),)))
    suez = result["ALT-SUEZ"]
    assert transit(suez) == (hours, arrival)
    assert suez.tcu_usage == (("TCU-REEFER-1", hours),)  # V3: 1,272 h > 1,200 h feeds GDP-TRANSIT-01 (M5)
    assert suez.legs[1].adjustments[0].hours == wait
    assert total(suez) == 450000
    assert_unchanged(result, "ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR")


def test_v4_unknown_closure_duration_makes_suez_transit_unknown_with_known_cost() -> None:
    result = estimates(replace(tf1_v1_request(), disruptions=(red_sea_closure(UNKNOWN),)))
    suez = result["ALT-SUEZ"]
    assert suez.status == EstimateStatus.TRANSIT_UNKNOWN
    assert "SEG-RED-SEA" in (suez.status_reason or "")
    assert (suez.total_transit_hours, suez.arrival_day, suez.transit_basis) == (None, None, Basis.UNKNOWN)
    assert suez.tcu_usage is None
    assert total(suez) == 450000  # EC-TTC-21: the surcharge still applies
    assert_unchanged(result, "ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR")


def test_v5_storm_at_airport_o_delays_air_by_48_hours() -> None:
    storm = _WeatherCondition("AIRPORT-O", 1, 2, "severe_storm")
    result = estimates(replace(tf1_v1_request(), weather_conditions=(storm,)))
    air = result["ALT-AIR"]
    assert transit(air) == (138, 7)
    assert [(a.rule_id, a.element_id, a.hours) for a in air.legs[1].adjustments] == [("TT-03", "AIRPORT-O", 48)]
    assert air.tcu_usage == (("TCU-AIR-P1", 138),)  # 138 h > 120 h feeds GDP-TRANSIT-01 (M5)
    assert_unchanged(result, "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR", "ALT-SUEZ")


def test_v8_port_d_capacity_delays_cape_and_suez_only() -> None:
    capacity = _Disruption("DIS-PORT-D-CAP", DisruptionKind.CAPACITY_RESTRICTION, "PORT-D", 30, 10, capacity_pct=50)
    request = tf1_v1_request()
    result = estimates(replace(request, disruptions=request.disruptions + (capacity,)))
    assert transit(result["ALT-CAPE"]) == (936, 40)
    assert transit(result["ALT-SUEZ"]) == (960, 41)
    for profile_id in ("ALT-CAPE", "ALT-SUEZ"):
        tt06 = [(a.rule_id, a.element_id, a.hours) for lg in result[profile_id].legs for a in lg.adjustments if a.rule_id == "TT-06"]
        assert tt06 == [("TT-06", "PORT-D", 72)]
    assert_unchanged(result, "ALT-AIR", "ALT-RAIL", "ALT-SEAAIR")


def test_v9_storm_on_rail_segment_is_not_modelled_and_changes_no_transit() -> None:
    storm = _WeatherCondition("SEG-EURASIA-RAIL", 1, 30, "severe_storm")
    result = estimates(replace(tf1_v1_request(), weather_conditions=(storm,)))
    assert_unchanged(result, *ALL)
    (note,) = result["ALT-RAIL"].not_modelled_notes
    assert note.text == "weather effect not modelled for rail and severe_storm at SEG-EURASIA-RAIL"
    assert all(not result[p].not_modelled_notes for p in ALL if p != "ALT-RAIL")


def test_v10_closure_removed_shortens_suez_and_drops_the_surcharge() -> None:
    result = estimates(replace(tf1_v1_request(), disruptions=()))
    suez = result["ALT-SUEZ"]
    assert transit(suez) == (624, 27)
    assert total(suez) == 400000 and suez.cost is not None
    surcharge = next(line for line in suez.cost.items if line.code == "disruption_surcharge")
    assert surcharge.applied is False
    assert_unchanged(result, "ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR")


def test_v11_valid_rail_quote_replaces_cost_and_transit() -> None:
    rail_quote = _Quote("Q-RAIL", "ALT-RAIL", (1, 30), 580000, "EUR", Basis.USER_PROVIDED, quoted_transit_hours=504)
    result = estimates(replace(tf1_v1_request(), quotes=(rail_quote,)))
    rail = result["ALT-RAIL"]
    assert transit(rail) == (504, 22)
    assert total(rail) == 580000 and rail.cost is not None
    assert (rail.transit_basis, rail.cost.total_basis, rail.cost.quote_id) == (Basis.USER_PROVIDED, Basis.USER_PROVIDED, "Q-RAIL")
    assert rail.tt_rules_applied is False and rail.legs == ()
    assert_unchanged(result, "ALT-AIR", "ALT-CAPE", "ALT-SEAAIR", "ALT-SUEZ")


def test_v12_excluding_air_filters_on_mode_class() -> None:
    selection = (ModeClass.OCEAN, ModeClass.ROAD, ModeClass.RAIL, ModeClass.MULTIMODAL)
    result = run(replace(tf1_v1_request(), mode_selection=selection))
    by_id = {e.profile_id: e for e in result.alternatives}
    assert by_id["ALT-AIR"].status == EstimateStatus.EXCLUDED
    assert "air" in [lg.mode for lg in by_id["ALT-SEAAIR"].legs]  # SEAAIR keeps its air legs
    assert_unchanged(by_id, "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR", "ALT-SUEZ")
    assert [u.mode_class for u in result.unavailable_modes] == [ModeClass.ROAD]


def test_v13_changing_the_current_plan_moves_the_change_fee() -> None:
    result = estimates(replace(tf1_v1_request(), current_plan_profile_id="ALT-CAPE"))
    assert (total(result["ALT-CAPE"]), total(result["ALT-SUEZ"])) == (496000, 470000)
    assert (result["ALT-CAPE"].is_current_plan, result["ALT-SUEZ"].is_current_plan) == (True, False)
    assert transit(result["ALT-CAPE"]) == (864, 37) and transit(result["ALT-SUEZ"]) == (888, 38)
    assert_unchanged(result, "ALT-AIR", "ALT-RAIL", "ALT-SEAAIR")


def test_v14_destination_without_route_profiles_makes_every_mode_unavailable() -> None:
    request = replace(tf1_v1_request(), destination_node="DEST-2", route_profiles=(), current_plan_profile_id=None)
    result = run(request)
    assert result.alternatives == ()
    assert [u.mode_class for u in result.unavailable_modes] == list(ModeClass)
    assert all("DEST-2" in u.reason for u in result.unavailable_modes)


# --- Recovery Planner ranks ------------------------------------------------------------


def _variant(name: str) -> _TtceRequest:
    v1 = tf1_v1_request()
    edits = {
        "V1": {},
        "V2": {"disruptions": (red_sea_closure(10),)},
        "V3": {"disruptions": (red_sea_closure(30),)},
        "V4": {"disruptions": (red_sea_closure(UNKNOWN),)},
        "V5": {"weather_conditions": (_WeatherCondition("AIRPORT-O", 1, 2, "severe_storm"),)},
        "V8": {"disruptions": v1.disruptions + (
            _Disruption("DIS-PORT-D-CAP", DisruptionKind.CAPACITY_RESTRICTION, "PORT-D", 30, 10, capacity_pct=50),)},
        "V9": {"weather_conditions": (_WeatherCondition("SEG-EURASIA-RAIL", 1, 30, "severe_storm"),)},
        "V10": {"disruptions": ()},
        "V11": {"quotes": (_Quote("Q-RAIL", "ALT-RAIL", (1, 30), 580000, "EUR", Basis.USER_PROVIDED, quoted_transit_hours=504),)},
        "V12": {"mode_selection": (ModeClass.OCEAN, ModeClass.ROAD, ModeClass.RAIL, ModeClass.MULTIMODAL)},
        "V13": {"current_plan_profile_id": "ALT-CAPE"},
    }[name]
    return replace(v1, **edits)


@pytest.mark.parametrize(
    ("variant", "expected"),
    [
        ("V1", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}),
        ("V2", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-SUEZ": 4, "ALT-CAPE": 5}),
        ("V3", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}),
        ("V4", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": None}),
        ("V5", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}),
        ("V8", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}),
        ("V9", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}),
        ("V10", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-SUEZ": 4, "ALT-CAPE": 5}),
        ("V11", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}),
        ("V12", {"ALT-AIR": None, "ALT-SEAAIR": 1, "ALT-RAIL": 2, "ALT-CAPE": 3, "ALT-SUEZ": 4}),
        ("V13", {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}),
    ],
)
def test_variant_ranks(variant: str, expected: dict[str, int | None]) -> None:
    assert ranks(plan(_variant(variant))) == expected


@pytest.mark.parametrize(
    ("variant", "candidate", "unmet"),
    [("V2", "ALT-SUEZ", 10500), ("V3", "ALT-SUEZ", 20500), ("V8", "ALT-CAPE", 13500), ("V8", "ALT-SUEZ", 14000),
     ("V10", "ALT-SUEZ", 7000), ("V11", "ALT-RAIL", 4500)],
)
def test_variant_unmet_demand(variant: str, candidate: str, unmet: int) -> None:
    candidates = {c.evaluation.candidate_id: c.evaluation for c in plan(_variant(variant)).candidates}
    assert candidates[candidate].resulting_total_unmet_demand == unmet


def test_v4_suez_has_no_arrival_or_unmet_value() -> None:
    suez = next(c for c in plan(_variant("V4")).candidates if c.evaluation.candidate_id == "ALT-SUEZ")
    assert (suez.rank, suez.evaluation.arrival_day, suez.evaluation.resulting_total_unmet_demand) == (None, None, None)
    assert "SEG-RED-SEA" in (suez.evaluation.not_ranked_reason or "")
    assert suez.evaluation.cost == 450000


def test_ec_rec_06_v4_supply_options_are_not_evaluable() -> None:
    option = _SupplyOption("OPT-1", OptionType.STOCK_TRANSFER, 5000, 3, UNKNOWN, Basis.USER_PROVIDED)
    result = plan(_variant("V4"), supply_options=(option,))
    opt = next(c for c in result.candidates if c.evaluation.candidate_id == "OPT-1")
    assert (opt.rank, opt.evaluation.evaluable) == (None, False)
    assert "current plan's arrival is unknown" in (opt.evaluation.not_ranked_reason or "")
    assert ranks(result)["ALT-AIR"] == 1


def test_v14_no_route_profiles_gives_no_candidates() -> None:
    request = replace(tf1_v1_request(), destination_node="DEST-2", route_profiles=(), current_plan_profile_id=None)
    result = plan(request, new_arrival_day=30)
    assert (result.status, result.candidates) == ("no_candidates", ())
