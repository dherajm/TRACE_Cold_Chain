"""TTCE transit-time rules TT-00 to TT-10 (`ttce-time-v1`; spec §9.2; CLAUDE.md §4.3).

Pure, integers only. Times are hours from the start of Day 1. Wherever a
required input or model rule is missing, transit becomes unknown with a reason
and is never estimated (FR-TTC-04). Legs completed before that point are kept;
later legs are not timed (P-22, Technical Design default).

Where the spec does not define an effect, transit is unknown rather than
guessed: a capacity restriction of unknown duration that has started (it may
or may not still be active), and more than one capacity restriction or weather
condition active on the same leg step.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from app.engines.ttce.inputs import (
    NOT_ESTIMABLE,
    Unknown,
    _Disruption,
    _Element,
    _Leg,
    _RouteProfile,
    _WeatherCondition,
)
from app.engines.ttce.rules import TT_00, TT_01, TT_02, TT_03, TT_05, TT_06, ceil_div
from app.models.common import DisruptionKind, LegMode

WindowStatus = Literal["inactive", "active", "started_unknown_end"]


@dataclass(frozen=True)
class _Adjustment:
    rule_id: str  # TT-01, TT-02, TT-03, TT-05, or TT-06
    element_id: str
    hours: int
    # The cause's position in the request: in `disruptions` for TT-01, TT-02, TT-05, and TT-06,
    # in `weather_conditions` for TT-03 (T-4c). Waits under one rule stay separate adjustments.
    cause_index: int


@dataclass(frozen=True)
class _LegTimeline:
    leg_index: int  # 1-based (P-19)
    from_node: str
    to_node: str
    segment_id: str
    mode: LegMode
    start_hour: int
    end_hour: int
    adjustments: tuple[_Adjustment, ...]
    travel_hours: int
    travel_derived_by_tt00: bool
    handling_hours: int
    duration_hours: int
    tcu_id: str | None
    carrier_id: str


@dataclass(frozen=True)
class _NotModelledNote:
    rule_id: str
    element_id: str
    mode: LegMode
    condition_code: str
    text: str


@dataclass(frozen=True)
class _Timeline:
    legs: tuple[_LegTimeline, ...]  # legs completed before transit became unknown
    leg_start_hours: tuple[int | None, ...]  # one per profile leg; None for legs never reached
    total_transit_hours: int | None  # TT-08; None when transit is unknown
    unknown_reason: str | None
    not_modelled_notes: tuple[_NotModelledNote, ...]
    tcu_usage: tuple[tuple[str, int], ...] | None  # TT-10, in order of first use; None when transit is unknown
    unknown_rule_id: str | None = None  # the walk step that made transit unknown, on the first unreached leg


class _TransitUnknown(Exception):
    def __init__(self, reason: str, rule_id: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.rule_id = rule_id  # the walk step that made transit unknown


def _window_hours(start_day: int, duration_days: int | Unknown) -> tuple[int, int | None]:
    """[(s − 1) × 24, (s − 1 + n) × 24); the end is None when the duration is unknown."""
    start = (start_day - 1) * 24
    if isinstance(duration_days, str):
        return start, None
    return start, start + duration_days * 24


def _window_status(start_day: int, duration_days: int | Unknown, t: int) -> WindowStatus:
    start, end = _window_hours(start_day, duration_days)
    if t < start:
        return "inactive"
    if end is None:
        return "started_unknown_end"
    return "active" if t < end else "inactive"


def _leg_travel_hours(leg: _Leg) -> tuple[int, bool] | None:
    """TT-00: travel_hours, or ceil(distance_km / planning_speed_kmh); None when neither is available."""
    if leg.travel_hours is not None:
        return leg.travel_hours, False
    if leg.distance_km is not None and leg.planning_speed_kmh is not None:
        return ceil_div(leg.distance_km, leg.planning_speed_kmh), True
    return None


def _wait_for_closures(
    t: int, rule_id: str, element_ids: Sequence[str], closures: Sequence[_Disruption], adjustments: list[_Adjustment],
    cause_index: Mapping[int, int],
) -> int:
    """TT-01 / TT-05: while a closure window on these elements contains t, move t to its end."""
    relevant = [closure for closure in closures if closure.element_id in element_ids]
    while True:
        for closure in relevant:
            if _window_status(closure.start_day, closure.duration_days, t) == "started_unknown_end":
                raise _TransitUnknown(
                    f"closure {closure.disruption_id} on {closure.element_id} has an unknown duration "
                    f"and has started by hour {t} ({rule_id})", rule_id,
                )
        active = [c for c in relevant if _window_status(c.start_day, c.duration_days, t) == "active"]
        if not active:
            return t
        closure = active[0]
        _, end = _window_hours(closure.start_day, closure.duration_days)
        assert end is not None
        adjustments.append(_Adjustment(rule_id, closure.element_id, end - t, cause_index[id(closure)]))
        t = end


def _capacity_delay(
    t: int, rule_id: str, element: _Element, restrictions: Sequence[_Disruption], adjustments: list[_Adjustment],
    cause_index: Mapping[int, int],
) -> int:
    """TT-02 / TT-06: add the element's capacity-delay hours for a restriction active at t."""
    statuses = [
        (restriction, _window_status(restriction.start_day, restriction.duration_days, t))
        for restriction in restrictions
        if restriction.element_id == element.element_id
    ]
    uncertain = [restriction for restriction, status in statuses if status == "started_unknown_end"]
    if uncertain:
        raise _TransitUnknown(
            f"capacity restriction {uncertain[0].disruption_id} on {element.element_id} has an unknown duration, "
            f"so whether it is active at hour {t} is unknown ({rule_id})", rule_id,
        )
    active = [restriction for restriction, status in statuses if status == "active"]
    if not active:
        return t
    if len(active) > 1:
        raise _TransitUnknown(
            f"{len(active)} capacity restrictions are active on {element.element_id} at hour {t}; "
            f"their combined effect is not modelled ({rule_id})", rule_id,
        )
    pct = active[0].capacity_pct
    table = element.capacity_delay_table
    assert pct is not None and table is not None  # guaranteed by the preconditions
    for threshold in sorted(table, key=lambda threshold: threshold.min_pct, reverse=True):
        if pct >= threshold.min_pct:
            if threshold.added_hours == NOT_ESTIMABLE:
                raise _TransitUnknown(f"capacity {pct} % on {element.element_id} is not estimable ({rule_id})", rule_id)
            adjustments.append(_Adjustment(rule_id, element.element_id, threshold.added_hours, cause_index[id(active[0])]))
            return t + threshold.added_hours
    raise _TransitUnknown(f"no capacity-delay threshold on {element.element_id} covers {pct} % ({rule_id})", rule_id)


def _weather_delay(
    t: int,
    leg: _Leg,
    elements: Mapping[str, _Element],
    conditions: Sequence[_WeatherCondition],
    adjustments: list[_Adjustment],
    notes: list[_NotModelledNote],
) -> int:
    """TT-03: departure-side weather; add the table's hours for (leg mode, condition), or note "not modelled"."""
    active = [
        condition
        for condition in conditions
        if condition.element_id in (leg.from_node, leg.segment_id)
        and _window_status(condition.start_day, condition.duration_days, t) == "active"
    ]
    if not active:
        return t
    if len(active) > 1:
        raise _TransitUnknown(
            f"{len(active)} weather conditions are active at the departure of {leg.from_node} via {leg.segment_id} "
            f"at hour {t}; their combined effect is not modelled ({TT_03})", TT_03,
        )
    condition = active[0]
    table = elements[condition.element_id].weather_delay_table
    assert table is not None  # guaranteed by the preconditions
    entry = next(
        (row for row in table if row.mode == leg.mode and row.condition_code == condition.condition_code), None
    )
    if entry is None:
        notes.append(
            _NotModelledNote(
                rule_id=TT_03,
                element_id=condition.element_id,
                mode=leg.mode,
                condition_code=condition.condition_code,
                text=(
                    f"weather effect not modelled for {leg.mode} and {condition.condition_code} "
                    f"at {condition.element_id}"
                ),
            )
        )
        return t
    adjustments.append(_Adjustment(TT_03, condition.element_id, entry.added_hours, next(i for i, c in enumerate(conditions) if c is condition)))
    return t + entry.added_hours


def _build_timeline(
    profile: _RouteProfile,
    ready_day: int,
    elements: Mapping[str, _Element],
    disruptions: Sequence[_Disruption],
    weather_conditions: Sequence[_WeatherCondition],
) -> _Timeline:
    """Apply TT-01 to TT-07 to each leg in order, then TT-08 and TT-10."""
    position = {id(disruption): index for index, disruption in enumerate(disruptions)}
    by_window = sorted(disruptions, key=lambda d: (d.start_day, d.element_id, d.disruption_id))
    closures = [d for d in by_window if d.kind == DisruptionKind.CLOSURE]
    restrictions = [d for d in by_window if d.kind == DisruptionKind.CAPACITY_RESTRICTION]
    ready_hour = (ready_day - 1) * 24
    t = ready_hour
    legs: list[_LegTimeline] = []
    starts: list[int | None] = []
    notes: list[_NotModelledNote] = []
    try:
        for index, leg in enumerate(profile.legs, start=1):
            start = t
            starts.append(start)
            adjustments: list[_Adjustment] = []
            t = _wait_for_closures(t, TT_01, (leg.from_node, leg.segment_id), closures, adjustments, position)
            t = _capacity_delay(t, TT_02, elements[leg.segment_id], restrictions, adjustments, position)
            t = _weather_delay(t, leg, elements, weather_conditions, adjustments, notes)
            travel = _leg_travel_hours(leg)
            if travel is None:
                raise _TransitUnknown(f"missing travel time on leg {index} ({leg.from_node} to {leg.to_node}) ({TT_00})", TT_00)
            travel_hours, derived_by_tt00 = travel
            t += travel_hours  # TT-04
            t = _wait_for_closures(t, TT_05, (leg.to_node,), closures, adjustments, position)
            t = _capacity_delay(t, TT_06, elements[leg.to_node], restrictions, adjustments, position)
            t += leg.arrival_handling_hours  # TT-07
            legs.append(
                _LegTimeline(
                    leg_index=index,
                    from_node=leg.from_node,
                    to_node=leg.to_node,
                    segment_id=leg.segment_id,
                    mode=leg.mode,
                    start_hour=start,
                    end_hour=t,
                    adjustments=tuple(adjustments),
                    travel_hours=travel_hours,
                    travel_derived_by_tt00=derived_by_tt00,
                    handling_hours=leg.arrival_handling_hours,
                    duration_hours=t - start,
                    tcu_id=leg.tcu_id,
                    carrier_id=leg.carrier_id,
                )
            )
    except _TransitUnknown as unknown:
        starts.extend([None] * (len(profile.legs) - len(starts)))
        return _Timeline(tuple(legs), tuple(starts), None, unknown.reason, tuple(notes), None, unknown.rule_id)

    usage: dict[str, int] = {}  # TT-10: hours of every leg that uses each TCU
    for timed in legs:
        if timed.tcu_id is not None:
            usage[timed.tcu_id] = usage.get(timed.tcu_id, 0) + timed.duration_hours
    return _Timeline(
        legs=tuple(legs),
        leg_start_hours=tuple(starts),
        total_transit_hours=t - ready_hour,  # TT-08
        unknown_reason=None,
        not_modelled_notes=tuple(notes),
        tcu_usage=tuple(usage.items()),
    )
