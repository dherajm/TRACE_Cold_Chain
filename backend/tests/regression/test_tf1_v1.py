"""TF-1 baseline variant V1: Stock-out Clock, TTCE, and Recovery Planner parts (CLAUDE.md §9.3; spec §11.2; AC-26 to AC-28).

The Clock check gives the current plan's arrival day (A = 38) directly; the
TTCE checks below compute it. Compliance and the recommendation (ALT-AIR) are
added with M5 and the orchestrator.
"""

import pytest

from app.engines.stockout.clock import _ClockResult, _run_kernel
from app.models.common import Basis, EstimateStatus, ModeClass
from tests.regression.tf1_network import estimates, plan, run, tf1_v1_request


def test_baseline_impact_for_current_plan() -> None:
    result = _run_kernel(opening_inventory=6000, daily_demand=500, safety_stock=1000, arrival_day=38, receipts=[])
    assert isinstance(result, _ClockResult)
    assert result.days_of_cover == 12
    assert result.breach_day == 11
    assert result.stockout_day == 13
    assert result.total_unmet_demand == 12500
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (12500, 13)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (13500, 11)


# --- TTCE (AC-26, AC-27, AC-28 TTCE part) ----------------------------------------------

V1_TRANSIT = {  # profile: (T, A, TCU usage)
    "ALT-AIR": (90, 5, (("TCU-AIR-P1", 90),)),
    "ALT-SEAAIR": (430, 19, (("TCU-REEFER-2", 360), ("TCU-AIR-A2", 70))),
    "ALT-RAIL": (552, 24, (("TCU-REEFER-R", 552),)),
    "ALT-CAPE": (864, 37, (("TCU-REEFER-1", 864),)),
    "ALT-SUEZ": (888, 38, (("TCU-REEFER-1", 888),)),
}

V1_COSTS = {  # profile: (applied line amounts in listing order, total)
    "ALT-AIR": ({"road_pre_carriage": 30000, "air_freight": 1050000, "fuel_surcharge": 157500,
                 "cold_chain_handling": 80000, "road_on_carriage": 30000, "change_fee": 20000}, 1367500),
    "ALT-SUEZ": ({"road_pre_carriage": 30000, "ocean_freight": 300000, "disruption_surcharge": 50000,
                  "reefer_fee": 40000, "road_on_carriage": 30000}, 450000),
    "ALT-CAPE": ({"road_pre_carriage": 30000, "ocean_freight": 360000, "bunker_surcharge": 36000,
                  "reefer_fee": 40000, "road_on_carriage": 30000, "change_fee": 20000}, 516000),
    "ALT-RAIL": ({"road_pre_carriage": 30000, "rail_freight": 520000, "reefer_fee": 40000,
                  "road_on_carriage": 30000, "change_fee": 20000}, 640000),
    "ALT-SEAAIR": ({"road_pre_carriage": 30000, "ocean_freight": 150000, "transshipment": 60000,
                    "air_freight": 600000, "fuel_surcharge": 90000, "cold_chain_handling": 80000,
                    "road_on_carriage": 30000, "change_fee": 20000}, 1060000),
}


@pytest.mark.parametrize("profile_id", list(V1_TRANSIT))
def test_ac26_transit_arrival_and_tcu_usage(profile_id: str) -> None:
    estimate = estimates(tf1_v1_request())[profile_id]
    transit, arrival, usage = V1_TRANSIT[profile_id]
    assert estimate.status == EstimateStatus.ESTIMATED
    assert (estimate.total_transit_hours, estimate.arrival_day, estimate.tcu_usage) == (transit, arrival, usage)
    assert estimate.arrival_hour_offset == transit
    assert estimate.transit_basis == Basis.DERIVED and estimate.tt_rules_applied is True


def test_ac26_suez_waits_264_hours_at_tt01_and_no_other_leg_is_adjusted() -> None:
    result = estimates(tf1_v1_request())
    found = [
        (estimate.profile_id, lg.leg_index, a.rule_id, a.element_id, a.hours)
        for estimate in result.values() for lg in estimate.legs for a in lg.adjustments
    ]
    assert found == [("ALT-SUEZ", 2, "TT-01", "SEG-RED-SEA", 264)]
    suez_ocean = result["ALT-SUEZ"].legs[1]
    assert (suez_ocean.start_hour, suez_ocean.end_hour, suez_ocean.duration_hours) == (72, 864, 792)


@pytest.mark.parametrize("profile_id", list(V1_COSTS))
def test_ac27_cost_items_bases_and_totals(profile_id: str) -> None:
    cost = estimates(tf1_v1_request())[profile_id].cost
    assert cost is not None
    amounts, total = V1_COSTS[profile_id]
    assert {line.code: line.amount for line in cost.items if line.applied} == amounts
    assert (cost.total, cost.currency, cost.total_basis) == (total, "EUR", Basis.DERIVED)
    assert all(line.rate_basis == Basis.SIMULATED for line in cost.items)
    assert "duties and tariffs: not modelled" in cost.excluded_items


def test_ac27_suez_change_fee_not_applied_while_current_plan() -> None:
    suez = estimates(tf1_v1_request())["ALT-SUEZ"]
    assert suez.is_current_plan is True and suez.cost is not None
    fee = next(line for line in suez.cost.items if line.code == "change_fee")
    assert (fee.applied, fee.rate, fee.not_applied_reason) == (False, 20000, "not applied: current plan")


def test_ac28_road_unavailable_and_versions_recorded() -> None:
    result = run(tf1_v1_request())
    assert [(u.mode_class, u.reason) for u in result.unavailable_modes] == [
        (ModeClass.ROAD, "no route profile for mode class road from ORIGIN to DEST"),
    ]
    assert [e.profile_id for e in result.alternatives] == ["ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR", "ALT-SUEZ"]
    assert (result.ttce_time_version, result.ttce_cost_version) == ("ttce-time-v1", "ttce-cost-v1")


# --- Recovery Planner (AC-28 ranking part) --------------------------------------------

V1_PLAN = {  # candidate: (prevents, maintains, breach day, stock-out day, unmet, rank)
    "ALT-AIR": (True, True, None, None, 0, 1),
    "ALT-SEAAIR": (False, False, 11, 13, 3000, 2),
    "ALT-RAIL": (False, False, 11, 13, 5500, 3),
    "ALT-CAPE": (False, False, 11, 13, 12000, 4),
    "ALT-SUEZ": (False, False, 11, 13, 12500, 5),
}


def test_ac28_candidate_evaluations_and_ranks() -> None:
    result = plan(tf1_v1_request())
    assert result.status == "candidates_present"
    assert {
        c.evaluation.candidate_id: (
            c.evaluation.prevents_stockout,
            c.evaluation.maintains_safety_stock,
            c.evaluation.resulting_breach_day,
            c.evaluation.resulting_stockout_day,
            c.evaluation.resulting_total_unmet_demand,
            c.rank,
        )
        for c in result.candidates
    } == V1_PLAN


def test_ac28_ranking_keys_and_current_plan() -> None:
    result = plan(tf1_v1_request())
    candidates = {c.evaluation.candidate_id: c for c in result.candidates}
    air = candidates["ALT-AIR"].ranking_keys
    assert air is not None
    assert (air.k3_total_unmet, air.k4_arrival_day, air.k5_cost) == (0, 5, 1367500)
    assert candidates["ALT-SUEZ"].evaluation.is_current_plan is True
    assert result.cost_comparability.comparable is True and result.cost_comparability.currencies == ("EUR",)
