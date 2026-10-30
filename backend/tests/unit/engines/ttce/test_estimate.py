"""TTCE alternatives, statuses, and preconditions (spec §9.5; contracts §4.4 to §4.6; FR-TTC-03 to FR-TTC-06)."""

from dataclasses import replace
from typing import Any

import pytest

from app.engines.ttce.estimate import TTCE_PRECONDITION_VIOLATED, TtcePreconditionViolated, _run_kernel
from app.engines.ttce.inputs import UNKNOWN, _CapacityThreshold, _Element, _WeatherDelay
from app.models.common import ChargeBasis, EstimateStatus, LegMode, ModeClass
from tests.unit.engines.ttce.builders import (
    closure,
    item,
    leg,
    profile,
    quote,
    request,
    restriction,
    run,
    weather,
)

ROAD = profile("P-ROAD", mode_class=ModeClass.ROAD)
AIR = profile("P-AIR", legs=(leg(mode=LegMode.AIR),), mode_class=ModeClass.AIR)
MULTI = profile(
    "P-MULTI",
    legs=(leg("A", "H", mode=LegMode.OCEAN), leg("H", "B", mode=LegMode.AIR)),
    mode_class=ModeClass.MULTIMODAL,
)


def statuses(**fields: Any) -> dict[str, tuple[EstimateStatus, str | None]]:
    return {e.profile_id: (e.status, e.status_reason) for e in run(**fields).alternatives}


def test_every_output_records_the_model_versions() -> None:
    result = run()
    assert (result.ttce_time_version, result.ttce_cost_version) == ("ttce-time-v1", "ttce-cost-v1")


def test_alternatives_are_ordered_by_profile_id() -> None:
    result = run(profiles=(ROAD, MULTI, AIR))
    assert [e.profile_id for e in result.alternatives] == ["P-AIR", "P-MULTI", "P-ROAD"]


def test_estimated_status_when_transit_and_cost_known() -> None:
    assert statuses(profiles=(ROAD,)) == {"P-ROAD": (EstimateStatus.ESTIMATED, None)}


def test_excluded_by_mode_selection_is_listed_but_not_estimated() -> None:
    result = run(profiles=(ROAD, AIR), mode_selection=(ModeClass.ROAD,))
    air = next(e for e in result.alternatives if e.profile_id == "P-AIR")
    assert (air.status, air.status_reason) == (EstimateStatus.EXCLUDED, "mode class air not selected")
    assert (air.legs, air.total_transit_hours, air.arrival_day, air.cost) == ((), None, None, None)


def test_excluded_by_route_deselection() -> None:
    assert statuses(profiles=(ROAD, AIR), excluded_profile_ids=("P-ROAD",))["P-ROAD"] == (
        EstimateStatus.EXCLUDED, "route deselected by the user",
    )


def test_mode_filtering_is_on_mode_class_so_multimodal_keeps_air_legs() -> None:
    result = run(profiles=(AIR, MULTI), mode_selection=(ModeClass.MULTIMODAL,))
    by_id = {e.profile_id: e for e in result.alternatives}
    assert by_id["P-AIR"].status == EstimateStatus.EXCLUDED
    assert by_id["P-MULTI"].status == EstimateStatus.ESTIMATED
    assert [lg.mode for lg in by_id["P-MULTI"].legs] == [LegMode.OCEAN, LegMode.AIR]


def test_ec_ttc_10_selected_modes_without_profiles_are_unavailable() -> None:
    result = run(profiles=(ROAD,), mode_selection=(ModeClass.ROAD, ModeClass.RAIL, ModeClass.AIR))
    assert [(u.mode_class, u.reason) for u in result.unavailable_modes] == [
        (ModeClass.AIR, "no route profile for mode class air from A to B"),
        (ModeClass.RAIL, "no route profile for mode class rail from A to B"),
    ]


def test_unselected_modes_are_not_reported_unavailable() -> None:
    assert run(profiles=(ROAD,), mode_selection=(ModeClass.ROAD,)).unavailable_modes == ()


def test_mode_whose_profiles_are_all_excluded_is_not_unavailable() -> None:
    result = run(profiles=(ROAD,), excluded_profile_ids=("P-ROAD",), mode_selection=(ModeClass.ROAD,))
    assert result.unavailable_modes == ()


def test_no_profiles_makes_every_selected_mode_unavailable() -> None:
    result = run(profiles=())
    assert result.alternatives == ()
    assert [u.mode_class for u in result.unavailable_modes] == list(ModeClass)


def test_transit_unknown_takes_precedence_over_cost_unknown() -> None:
    p = profile(legs=(leg(travel_hours=None, cost_items=(item("x", UNKNOWN),)),))
    ((status, _),) = statuses(profiles=(p,)).values()
    assert status == EstimateStatus.TRANSIT_UNKNOWN


def test_cost_unknown_status_carries_the_cost_reason() -> None:
    p = profile(legs=(leg(cost_items=(item("x", UNKNOWN),)),))
    ((status, reason),) = statuses(profiles=(p,)).values()
    assert status == EstimateStatus.COST_UNKNOWN and "x" in (reason or "")


def test_is_current_plan_flag() -> None:
    result = run(profiles=(ROAD, AIR), current_plan_profile_id="P-AIR")
    assert {e.profile_id: e.is_current_plan for e in result.alternatives} == {"P-AIR": True, "P-ROAD": False}


def test_kernel_is_deterministic() -> None:
    req = request(profiles=(ROAD, AIR, MULTI), disruptions=(closure("S-AB", 1, 2),))
    assert _run_kernel(req) == _run_kernel(req)


def test_temperature_inputs_do_not_exist_in_the_ttce() -> None:
    # Temperature and climate affect compliance only (spec §9.2); the TTCE accepts no such input.
    fields = set(request().__dataclass_fields__)
    assert not {name for name in fields if "temp" in name or "climate" in name or "ambient" in name or "season" in name}


# --- Preconditions (contracts §4.6) --------------------------------------------------


def violation(**fields: Any) -> TtcePreconditionViolated:
    with pytest.raises(TtcePreconditionViolated) as raised:
        _run_kernel(request(**fields))
    assert raised.value.code == TTCE_PRECONDITION_VIOLATED
    return raised.value


def test_ec_ttc_12_capacity_restriction_without_a_capacity_table_is_a_violation() -> None:
    assert "no capacity-delay table" in str(violation(disruptions=(restriction("B", 1, 2, 50),)))


def test_ec_ttc_12a_weather_without_any_weather_table_is_a_violation() -> None:
    assert "no weather-delay table" in str(violation(weather_conditions=(weather("B", 1, 2),)))


def test_weather_on_element_whose_table_lacks_the_entry_is_accepted() -> None:
    table = (_WeatherDelay(LegMode.AIR, "storm_warning", 6),)
    result = run(elements=(_Element("A", weather_delay_table=table),), weather_conditions=(weather("A", 1, 2),))
    assert result.alternatives[0].status == EstimateStatus.ESTIMATED


@pytest.mark.parametrize(
    "fields",
    [
        {"ready_day": 0},
        {"ready_day": True},
        {"current_plan_profile_id": "P-NONE"},
        {"excluded_profile_ids": ("P-NONE",)},
        {"disruptions": (closure("X", 1, 2),)},
        {"disruptions": (closure("A", 0, 2),)},
        {"disruptions": (closure("A", 1, -1),)},
        {"weather_conditions": (weather("X", 1, 2),)},
        {"quotes": (quote("P-NONE"),)},
        {"quotes": (quote(), quote(quote_id="Q-2"))},
        {"quotes": (quote(validity=(5, 2)),)},
        {"quotes": (quote(total_amount=-1),)},
        {"profiles": (profile(), profile())},
        {"profiles": (profile(legs=(leg(travel_hours=None, distance_km=100, planning_speed_kmh=0),)),)},
        {"profiles": (profile(legs=(leg(travel_hours=-1),)),)},
        {"profiles": (profile(legs=(leg(cost_items=(item("x", -5),)),)),)},
        {"profiles": (profile(legs=(leg(cost_items=(item("x", 1), item("x", 2))),)),)},
        {"profiles": (profile(legs=(leg(cost_items=(item("change_fee", 1),)),)),)},
        {"profiles": (profile(legs=(leg(cost_items=(item("p", 10, charge_basis=ChargeBasis.PCT_OF, pct_of_codes=("none",)),)),)),)},
        {"profiles": (profile(legs=(leg(cost_items=(item("x", 1, pct_of_codes=("x",)),)),)),)},
        {"profiles": (profile(legs=(leg(cost_items=(item("x", 1, condition="sometimes"),)),)),)},
        {"profiles": (profile(legs=(leg(cost_items=(item("x", 1, condition="when_disruption_active:X"),)),)),)},
        {"profiles": (profile(change_fee=-1),)},
    ],
)
def test_broken_preconditions_raise(fields: dict[str, Any]) -> None:
    violation(**fields)


def test_profile_must_run_between_the_request_origin_and_destination() -> None:
    req = request(profiles=(profile(),))
    with pytest.raises(TtcePreconditionViolated):
        _run_kernel(replace(req, destination_node="C"))


def test_profile_needs_at_least_one_leg() -> None:
    req = request(profiles=(profile(),))
    with pytest.raises(TtcePreconditionViolated, match="has no legs"):
        _run_kernel(replace(req, route_profiles=(replace(req.route_profiles[0], legs=()),)))


@pytest.mark.parametrize(
    "legs",
    [
        (leg("A", "B"), leg("C", "D")),  # gap between legs
        (leg("B", "C"),),  # does not start at the origin
        (leg("A", "B"), leg("B", "C")),  # does not end at the destination
    ],
)
def test_legs_must_connect_origin_to_destination(legs: tuple[Any, ...]) -> None:
    p = replace(profile(), legs=legs)  # keeps origin A and destination B
    req = request(profiles=(p,), extra_nodes=("C", "D"))
    with pytest.raises(TtcePreconditionViolated, match="must connect"):
        _run_kernel(req)


def test_capacity_restriction_needs_a_percentage_in_range() -> None:
    table = (_Element("B", capacity_delay_table=(_CapacityThreshold(0, 0),)),)
    violation(elements=table, disruptions=(restriction("B", 1, 2, 101),))
    violation(elements=table, disruptions=(replace(restriction("B", 1, 2, 50), capacity_pct=None),))
    violation(disruptions=(replace(closure("A", 1, 2), capacity_pct=50),))
