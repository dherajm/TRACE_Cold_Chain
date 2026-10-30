"""TTCE transit-time rules TT-00 to TT-10 (spec §9.2; CLAUDE.md §4.3; FR-TTC-01, FR-TTC-04; EC-TTC)."""

from typing import Any

import pytest

from app.engines.ttce.estimate import _Estimate
from app.engines.ttce.inputs import NOT_ESTIMABLE, UNKNOWN, _CapacityThreshold, _Element, _Leg, _WeatherDelay
from app.models.common import EstimateStatus, LegMode
from tests.unit.engines.ttce.builders import closure, leg, only, profile, restriction, weather

CAPACITY_TABLE = (
    _CapacityThreshold(100, 0), _CapacityThreshold(75, 24), _CapacityThreshold(50, 72),
    _CapacityThreshold(25, 168), _CapacityThreshold(0, NOT_ESTIMABLE),
)


def single(*legs: _Leg, **fields: Any) -> _Estimate:
    return only(profiles=(profile(legs=legs),), **fields)


def adjustments(estimate: _Estimate) -> list[tuple[int, str, str, int]]:
    return [(lg.leg_index, a.rule_id, a.element_id, a.hours) for lg in estimate.legs for a in lg.adjustments]


# --- TT-00, TT-04, TT-07 -----------------------------------------------------


def test_ec_ttc_04_travel_from_distance_and_speed() -> None:
    estimate = single(leg(travel_hours=None, distance_km=1000, planning_speed_kmh=60))
    assert estimate.legs[0].travel_hours == 17
    assert estimate.legs[0].travel_derived_by_tt00 is True
    assert estimate.total_transit_hours == 17


def test_travel_hours_take_precedence_over_distance() -> None:
    estimate = single(leg(travel_hours=5, distance_km=1000, planning_speed_kmh=60))
    assert estimate.legs[0].travel_hours == 5
    assert estimate.legs[0].travel_derived_by_tt00 is False


def test_ec_ttc_05_missing_travel_time_makes_transit_unknown() -> None:
    estimate = single(leg(travel_hours=None))
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert "missing travel time" in (estimate.status_reason or "")
    assert estimate.total_transit_hours is None and estimate.arrival_day is None


def test_leg_duration_is_travel_plus_handling() -> None:
    estimate = single(leg("A", "B", travel_hours=12, arrival_handling_hours=24), leg("B", "C", travel_hours=18))
    assert [(lg.start_hour, lg.end_hour, lg.duration_hours) for lg in estimate.legs] == [(0, 36, 36), (36, 54, 18)]
    assert estimate.total_transit_hours == 54


# --- TT-08, TT-09 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("ready_day", "transit", "arrival_day", "offset"),
    [(1, 48, 3, 48), (1, 47, 3, 47), (1, 49, 4, 49), (1, 0, 1, 0), (3, 24, 4, 72), (3, 25, 5, 73)],
)
def test_ec_ttc_17_arrival_day_and_hour_offset(ready_day: int, transit: int, arrival_day: int, offset: int) -> None:
    estimate = single(leg(travel_hours=transit), ready_day=ready_day)
    assert estimate.total_transit_hours == transit
    assert estimate.arrival_day == arrival_day
    assert estimate.arrival_hour_offset == offset


def test_ready_day_offsets_the_start_but_not_t() -> None:
    estimate = single(leg(travel_hours=10), ready_day=2)
    assert (estimate.legs[0].start_hour, estimate.legs[0].end_hour) == (24, 34)
    assert estimate.total_transit_hours == 10


# --- TT-01, TT-05 closures ----------------------------------------------------


@pytest.mark.parametrize("element_id", ["A", "S-AB"])
def test_tt01_departure_closure_on_node_or_segment_waits_to_window_end(element_id: str) -> None:
    estimate = single(leg(travel_hours=10), disruptions=(closure(element_id, 1, 2),))
    assert adjustments(estimate) == [(1, "TT-01", element_id, 48)]
    assert estimate.total_transit_hours == 58


def test_ec_ttc_02_back_to_back_closures_wait_repeatedly() -> None:
    estimate = single(leg(travel_hours=10), disruptions=(closure("S-AB", 1, 2), closure("S-AB", 3, 1)))
    assert adjustments(estimate) == [(1, "TT-01", "S-AB", 48), (1, "TT-01", "S-AB", 24)]
    assert estimate.total_transit_hours == 82


def test_ec_ttc_02_overlapping_closures_on_node_and_segment() -> None:
    estimate = single(leg(travel_hours=10), disruptions=(closure("A", 1, 3), closure("S-AB", 2, 3)))
    assert sum(hours for *_, hours in adjustments(estimate)) == 96
    assert estimate.legs[0].end_hour == 106


def test_ec_ttc_03_segment_closure_starting_after_departure_is_ignored() -> None:
    estimate = single(leg(travel_hours=100), disruptions=(closure("S-AB", 2, 5),))
    assert adjustments(estimate) == []
    assert estimate.total_transit_hours == 100


def test_ec_ttc_18_closure_ending_at_the_ready_hour_causes_no_wait() -> None:
    estimate = single(leg(travel_hours=10), ready_day=3, disruptions=(closure("S-AB", 1, 2),))
    assert adjustments(estimate) == []
    assert estimate.total_transit_hours == 10


def test_ec_ttc_01_started_closure_of_unknown_duration_makes_transit_unknown() -> None:
    estimate = single(leg(travel_hours=10), disruptions=(closure("S-AB", 1, UNKNOWN, "CL-X"),))
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert "S-AB" in (estimate.status_reason or "") and "CL-X" in (estimate.status_reason or "")
    assert (estimate.total_transit_hours, estimate.arrival_day, estimate.tcu_usage) == (None, None, None)


def test_unknown_closure_that_starts_during_a_wait_makes_transit_unknown() -> None:
    estimate = single(leg(travel_hours=10), disruptions=(closure("A", 1, 2), closure("S-AB", 2, UNKNOWN)))
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN


def test_unknown_closure_not_yet_started_has_no_effect() -> None:
    estimate = single(leg(travel_hours=10), disruptions=(closure("S-AB", 5, UNKNOWN),))
    assert estimate.status == EstimateStatus.ESTIMATED
    assert estimate.total_transit_hours == 10


def test_tt05_arrival_closure_waits_at_the_arrival_node() -> None:
    estimate = single(leg(travel_hours=10, arrival_handling_hours=5), disruptions=(closure("B", 1, 1),))
    assert adjustments(estimate) == [(1, "TT-05", "B", 14)]
    assert estimate.total_transit_hours == 29


def test_closure_on_the_arrival_node_does_not_hold_departure() -> None:
    estimate = single(leg(travel_hours=30), disruptions=(closure("B", 1, 1),))
    assert adjustments(estimate) == []


# --- TT-02, TT-06 capacity ----------------------------------------------------


@pytest.mark.parametrize(("pct", "hours"), [(100, 0), (80, 24), (75, 24), (50, 72), (25, 168)])
def test_tt02_segment_capacity_adds_table_hours(pct: int, hours: int) -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("S-AB", capacity_delay_table=CAPACITY_TABLE),),
        disruptions=(restriction("S-AB", 1, 2, pct),),
    )
    assert adjustments(estimate) == [(1, "TT-02", "S-AB", hours)]
    assert estimate.total_transit_hours == 10 + hours


def test_tt06_node_capacity_applies_at_arrival() -> None:
    estimate = single(
        leg(travel_hours=10, arrival_handling_hours=2),
        elements=(_Element("B", capacity_delay_table=CAPACITY_TABLE),),
        disruptions=(restriction("B", 1, 2, 50),),
    )
    assert adjustments(estimate) == [(1, "TT-06", "B", 72)]
    assert estimate.total_transit_hours == 84


def test_capacity_restriction_inactive_at_t_adds_nothing() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("B", capacity_delay_table=CAPACITY_TABLE),),
        disruptions=(restriction("B", 3, 2, 50),),
    )
    assert adjustments(estimate) == []


def test_ec_ttc_11_capacity_below_25_percent_is_not_estimable() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("B", capacity_delay_table=CAPACITY_TABLE),),
        disruptions=(restriction("B", 1, 2, 20),),
    )
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert "not estimable" in (estimate.status_reason or "")


def test_capacity_restriction_of_unknown_duration_makes_transit_unknown() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("S-AB", capacity_delay_table=CAPACITY_TABLE),),
        disruptions=(restriction("S-AB", 1, UNKNOWN, 80),),
    )
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert "unknown duration" in (estimate.status_reason or "")


def test_two_active_capacity_restrictions_on_one_element_make_transit_unknown() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("S-AB", capacity_delay_table=CAPACITY_TABLE),),
        disruptions=(restriction("S-AB", 1, 2, 80, "CAP-1"), restriction("S-AB", 1, 3, 50, "CAP-2")),
    )
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert "not modelled" in (estimate.status_reason or "")


def test_threshold_gap_makes_transit_unknown() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("S-AB", capacity_delay_table=(_CapacityThreshold(50, 10),)),),
        disruptions=(restriction("S-AB", 1, 2, 40),),
    )
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN


# --- TT-03 weather --------------------------------------------------------------


STORM_TABLE = (_WeatherDelay(LegMode.ROAD, "severe_storm", 48),)


@pytest.mark.parametrize("element_id", ["A", "S-AB"])
def test_tt03_departure_weather_with_a_table_entry_adds_hours(element_id: str) -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element(element_id, weather_delay_table=STORM_TABLE),),
        weather_conditions=(weather(element_id, 1, 2),),
    )
    assert adjustments(estimate) == [(1, "TT-03", element_id, 48)]
    assert estimate.total_transit_hours == 58
    assert estimate.not_modelled_notes == ()


def test_ec_ttc_13_missing_mode_or_condition_entry_is_noted_not_modelled() -> None:
    estimate = single(
        leg(travel_hours=10, mode=LegMode.RAIL),
        elements=(_Element("S-AB", weather_delay_table=STORM_TABLE),),
        weather_conditions=(weather("S-AB", 1, 2),),
    )
    assert estimate.status == EstimateStatus.ESTIMATED
    assert estimate.total_transit_hours == 10
    (note,) = estimate.not_modelled_notes
    assert (note.rule_id, note.element_id, note.mode, note.condition_code) == ("TT-03", "S-AB", LegMode.RAIL, "severe_storm")
    assert note.text == "weather effect not modelled for rail and severe_storm at S-AB"


def test_empty_weather_table_is_accepted_and_noted() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("S-AB", weather_delay_table=()),),
        weather_conditions=(weather("S-AB", 1, 2),),
    )
    assert estimate.total_transit_hours == 10 and len(estimate.not_modelled_notes) == 1


def test_weather_only_checked_on_the_departure_side() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("B", weather_delay_table=STORM_TABLE),),
        weather_conditions=(weather("B", 1, 2),),
    )
    assert adjustments(estimate) == [] and estimate.not_modelled_notes == ()


def test_weather_ended_before_departure_has_no_effect() -> None:
    estimate = single(
        leg(travel_hours=10),
        ready_day=3,
        elements=(_Element("A", weather_delay_table=STORM_TABLE),),
        weather_conditions=(weather("A", 1, 2),),
    )
    assert adjustments(estimate) == []


def test_two_active_weather_conditions_make_transit_unknown() -> None:
    estimate = single(
        leg(travel_hours=10),
        elements=(_Element("A", weather_delay_table=STORM_TABLE), _Element("S-AB", weather_delay_table=STORM_TABLE)),
        weather_conditions=(weather("A", 1, 2), weather("S-AB", 1, 2)),
    )
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN


# --- TT-10 TCU usage and partial timelines ---------------------------------------


def test_tt10_tcu_usage_sums_leg_durations_including_waits() -> None:
    estimate = single(
        leg("A", "B", travel_hours=10, tcu_id="TCU-1"),
        leg("B", "C", travel_hours=20, tcu_id="TCU-2"),
        leg("C", "D", travel_hours=5, arrival_handling_hours=1, tcu_id="TCU-1"),
        leg("D", "E", travel_hours=7, tcu_id=None),
        disruptions=(closure("S-BC", 1, 1),),
    )
    assert estimate.tcu_usage == (("TCU-1", 16), ("TCU-2", 34))


def test_p22_partial_timeline_keeps_completed_legs_only() -> None:
    estimate = single(
        leg("A", "B", travel_hours=10),
        leg("B", "C", travel_hours=10),
        leg("C", "D", travel_hours=10),
        disruptions=(closure("S-BC", 1, UNKNOWN),),
    )
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert [lg.leg_index for lg in estimate.legs] == [1]
    assert estimate.tcu_usage is None
    assert "transit unknown" in (estimate.tcu_usage_unknown_reason or "")
