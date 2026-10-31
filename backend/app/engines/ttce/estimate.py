"""TTCE entry point: alternatives, statuses, and preconditions (spec §9, §9.5; contracts §4; FR-TTC-01 to FR-TTC-06).

Pure: no I/O, clock reads, or randomness. Integers only.

The kernel's inputs and result are private structures that must not be
serialized, persisted, or passed across a component boundary (Technical
Design §5.3). The contract-facing path is `app.engines.ttce.boundary`.

The orchestrator and workspace guarantee the preconditions (contracts §4.6),
including the delay-table rules of FR-TTC-05, which return HTTP 422 at that
boundary (C-04, architecture ADR-19). Here a broken precondition is a
contract violation and raises `TtcePreconditionViolated`.

Not implemented: the display-only calendar arrival time from
`analysis_start_date` (TT-09). It needs date arithmetic, and engines may not
import `datetime` (architecture §5.2 rule 6, enforced by the import tests).
"""

from dataclasses import dataclass

from app.engines.ttce.cost import CHANGE_FEE_CODE, _cost_breakdown, _CostBreakdown
from app.engines.ttce.inputs import (
    ALWAYS,
    NOT_ESTIMABLE,
    UNKNOWN,
    WHEN_DISRUPTION_ACTIVE,
    _Element,
    _RouteProfile,
    _TtceRequest,
)
from app.engines.ttce.quotes import _quote_usage, _quoted_cost, _QuoteUsage
from app.engines.ttce.rules import TQ_01, TTCE_COST_VERSION, TTCE_TIME_VERSION, ceil_div
from app.engines.ttce.timeline import _build_timeline, _LegTimeline, _NotModelledNote
from app.models.common import Basis, ChargeBasis, DisruptionKind, EstimateStatus, ModeClass

TTCE_PRECONDITION_VIOLATED = "TTCE_PRECONDITION_VIOLATED"


class TtcePreconditionViolated(ValueError):
    """A caller broke a precondition the orchestrator guarantees (contracts §4.6, §12)."""

    code = TTCE_PRECONDITION_VIOLATED


@dataclass(frozen=True)
class _Estimate:
    profile_id: str
    mode_class: ModeClass
    is_current_plan: bool
    status: EstimateStatus
    status_reason: str | None  # set for transit_unknown, cost_unknown, and excluded
    legs: tuple[_LegTimeline, ...]  # empty when excluded or when a quote supplied transit
    tt_rules_applied: bool  # false when a quote supplied transit hours (TQ-01, EC-TTC-16)
    total_transit_hours: int | None  # TT-08
    transit_basis: Basis | None  # derived, a quote's basis, or unknown; None when excluded
    arrival_day: int | None  # TT-09
    arrival_hour_offset: int | None  # (ready_day − 1) × 24 + T
    tcu_usage: tuple[tuple[str, int], ...] | None  # TT-10
    tcu_usage_unknown_reason: str | None
    cost: _CostBreakdown | None  # None when excluded
    not_modelled_notes: tuple[_NotModelledNote, ...]
    quote_usage: _QuoteUsage | None
    transit_unknown_rule_id: str | None = None  # the walk step that made transit unknown (TT rules applied only)


@dataclass(frozen=True)
class _UnavailableMode:
    mode_class: ModeClass
    reason: str


@dataclass(frozen=True)
class _TtceResult:
    alternatives: tuple[_Estimate, ...]  # ordered by profile_id (P-21, Technical Design default)
    unavailable_modes: tuple[_UnavailableMode, ...]  # selected modes with no route profile
    ttce_time_version: str
    ttce_cost_version: str


# --- Preconditions (contracts §4.6) -----------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TtcePreconditionViolated(message)


def _require_int(value: object, minimum: int, field: str) -> None:
    _require(_is_int(value) and value >= minimum, f"{field} must be an integer of at least {minimum}")  # type: ignore[operator]


def _require_int_or_unknown(value: object, minimum: int, field: str) -> None:
    if value != UNKNOWN:
        _require_int(value, minimum, field)


def _check_elements(request: _TtceRequest) -> dict[str, _Element]:
    elements: dict[str, _Element] = {}
    for element in request.nodes + request.segments:
        _require(element.element_id not in elements, f"duplicate node or segment ID {element.element_id}")
        elements[element.element_id] = element
        for threshold in element.capacity_delay_table or ():
            _require_int(threshold.min_pct, 0, f"{element.element_id} capacity threshold")
            _require(threshold.min_pct <= 100, f"{element.element_id} capacity threshold above 100 %")
            if threshold.added_hours != NOT_ESTIMABLE:
                _require_int(threshold.added_hours, 0, f"{element.element_id} capacity delay hours")
        for delay in element.weather_delay_table or ():
            _require_int(delay.added_hours, 0, f"{element.element_id} weather delay hours")
    return elements


def _check_profile(profile: _RouteProfile, request: _TtceRequest, elements: dict[str, _Element]) -> None:
    pid = profile.profile_id
    _require(
        (profile.origin_node, profile.destination_node) == (request.current_node, request.destination_node),
        f"route profile {pid} does not run from {request.current_node} to {request.destination_node}",
    )
    _require(bool(profile.legs), f"route profile {pid} has no legs")
    stops = [profile.origin_node] + [node for leg in profile.legs for node in (leg.from_node, leg.to_node)]
    stops.append(profile.destination_node)
    _require(
        all(stops[i] == stops[i + 1] for i in range(0, len(stops), 2)),
        f"route profile {pid}: legs must connect {profile.origin_node} to {profile.destination_node} in order",
    )
    _require_int_or_unknown(profile.change_fee, 0, f"{pid} change_fee")
    items = [item for leg in profile.legs for item in leg.cost_items]
    codes = [item.code for item in items] + [CHANGE_FEE_CODE]
    _require(len(codes) == len(set(codes)), f"route profile {pid} has duplicate cost-item codes")
    priced = {item.code for item in items if item.charge_basis != ChargeBasis.PCT_OF}
    for index, leg in enumerate(profile.legs, start=1):
        where = f"{pid} leg {index}"
        for element_id in (leg.from_node, leg.to_node, leg.segment_id):
            _require(element_id in elements, f"{where} references unknown node or segment {element_id}")
        for field in ("travel_hours", "distance_km"):
            if getattr(leg, field) is not None:
                _require_int(getattr(leg, field), 0, f"{where} {field}")
        if leg.planning_speed_kmh is not None:
            _require_int(leg.planning_speed_kmh, 1, f"{where} planning_speed_kmh")
        _require_int(leg.arrival_handling_hours, 0, f"{where} arrival_handling_hours")
        for item in leg.cost_items:
            _require_int_or_unknown(item.rate, 0, f"{where} {item.code} rate")
            is_pct = item.charge_basis == ChargeBasis.PCT_OF
            _require(
                bool(item.pct_of_codes) == is_pct and set(item.pct_of_codes) <= priced,
                f"{where} {item.code}: pct_of items must reference priced items of the same profile",
            )
            _require(
                item.condition == ALWAYS
                or (item.condition.startswith(WHEN_DISRUPTION_ACTIVE)
                    and item.condition.removeprefix(WHEN_DISRUPTION_ACTIVE) in elements),
                f"{where} {item.code}: unrecognised condition {item.condition}",
            )


def _check_preconditions(request: _TtceRequest) -> dict[str, _Element]:
    _require_int(request.ready_day, 1, "ready_day")
    elements = _check_elements(request)
    profile_ids = [profile.profile_id for profile in request.route_profiles]
    _require(len(profile_ids) == len(set(profile_ids)), "duplicate route profile IDs")
    for profile in request.route_profiles:
        _check_profile(profile, request, elements)
    _require(
        request.current_plan_profile_id is None or request.current_plan_profile_id in profile_ids,
        f"current plan {request.current_plan_profile_id} is not among the route profiles",
    )
    _require(set(request.excluded_profile_ids) <= set(profile_ids), "an excluded profile is not among the route profiles")
    _require(all(mode in ModeClass for mode in request.mode_selection), "mode_selection holds an unknown mode class")

    disruption_ids = [disruption.disruption_id for disruption in request.disruptions]
    _require(len(disruption_ids) == len(set(disruption_ids)), "duplicate disruption IDs")  # T-4c: they key adjustments
    for disruption in request.disruptions:
        where = f"disruption {disruption.disruption_id}"
        _require(disruption.element_id in elements, f"{where} references unknown element {disruption.element_id}")
        _require_int(disruption.start_day, 1, f"{where} start_day")
        _require_int_or_unknown(disruption.duration_days, 0, f"{where} duration_days")
        if disruption.kind == DisruptionKind.CAPACITY_RESTRICTION:
            # FR-TTC-05: a capacity restriction needs a capacity-delay table (EC-TTC-12).
            _require(
                elements[disruption.element_id].capacity_delay_table is not None,
                f"{where}: no capacity-delay table for {disruption.element_id}",
            )
            _require_int(disruption.capacity_pct, 0, f"{where} capacity_pct")
            _require(disruption.capacity_pct <= 100, f"{where} capacity_pct above 100")  # type: ignore[operator]
        else:
            _require(disruption.capacity_pct is None, f"{where}: a closure has no capacity_pct")

    for condition in request.weather_conditions:
        where = f"weather condition on {condition.element_id}"
        _require(condition.element_id in elements, f"{where} references an unknown element")
        # FR-TTC-05: weather needs a weather-delay table, which may lack the (mode, condition) entry (EC-TTC-12a).
        _require(
            elements[condition.element_id].weather_delay_table is not None,
            f"{where}: no weather-delay table for {condition.element_id}",
        )
        _require_int(condition.start_day, 1, f"{where} start_day")
        _require_int(condition.duration_days, 0, f"{where} duration_days")

    if request.shipment is not None:
        _require_int_or_unknown(request.shipment.quantity, 0, "shipment quantity")
        packaging = request.shipment.packaging_profile
        if packaging != UNKNOWN:
            assert not isinstance(packaging, str)
            for field in ("units_per_pallet", "gross_kg_per_pallet", "pallets_per_container"):
                _require_int(getattr(packaging, field), 1, f"packaging {field}")

    quoted = [quote.profile_id for quote in request.quotes]
    _require(set(quoted) <= set(profile_ids), "a quote references an unknown route profile")
    _require(len(quoted) == len(set(quoted)), "more than one quote for the same route profile")
    for quote in request.quotes:
        if quote.validity != UNKNOWN:
            assert not isinstance(quote.validity, str)
            valid_from, valid_until = quote.validity
            _require_int(valid_from, 1, f"quote {quote.quote_id} valid_from_day")
            _require_int(valid_until, valid_from, f"quote {quote.quote_id} valid_until_day")
        _require_int(quote.total_amount, 0, f"quote {quote.quote_id} total_amount")
        if quote.quoted_transit_hours is not None:
            _require_int(quote.quoted_transit_hours, 0, f"quote {quote.quote_id} quoted_transit_hours")
    return elements


# --- Estimation -------------------------------------------------------------


def _excluded(profile: _RouteProfile, is_current_plan: bool, reason: str) -> _Estimate:
    return _Estimate(
        profile_id=profile.profile_id,
        mode_class=profile.mode_class,
        is_current_plan=is_current_plan,
        status=EstimateStatus.EXCLUDED,
        status_reason=reason,
        legs=(),
        tt_rules_applied=False,
        total_transit_hours=None,
        transit_basis=None,
        arrival_day=None,
        arrival_hour_offset=None,
        tcu_usage=None,
        tcu_usage_unknown_reason=None,
        cost=None,
        not_modelled_notes=(),
        quote_usage=None,
    )


def _estimate(profile: _RouteProfile, request: _TtceRequest, elements: dict[str, _Element]) -> _Estimate:
    is_current_plan = profile.profile_id == request.current_plan_profile_id
    if profile.profile_id in request.excluded_profile_ids:
        return _excluded(profile, is_current_plan, "route deselected by the user")
    if profile.mode_class not in request.mode_selection:
        return _excluded(profile, is_current_plan, f"mode class {profile.mode_class} not selected")

    quote = next((q for q in request.quotes if q.profile_id == profile.profile_id), None)
    usage = _quote_usage(quote) if quote is not None else None
    replaced = usage.replaced if usage is not None else ()

    timeline = _build_timeline(profile, request.ready_day, elements, request.disruptions, request.weather_conditions)
    if "transit" in replaced:
        assert quote is not None and quote.quoted_transit_hours is not None
        transit, transit_basis, unknown_reason = quote.quoted_transit_hours, quote.basis, None
        legs, notes, tcu_usage = (), (), None
        tcu_reason: str | None = (
            f"transit taken from quote {quote.quote_id}, so legs were not timed and TCU usage is unknown ({TQ_01})"
        )
    else:
        transit, unknown_reason = timeline.total_transit_hours, timeline.unknown_reason
        transit_basis = Basis.DERIVED if transit is not None else Basis.UNKNOWN
        legs, notes, tcu_usage = timeline.legs, timeline.not_modelled_notes, timeline.tcu_usage
        tcu_reason = None if transit is not None else f"transit unknown: {unknown_reason}"

    if "cost" in replaced:
        assert quote is not None
        cost = _quoted_cost(quote)
    else:
        cost = _cost_breakdown(profile, timeline.leg_start_hours, request.shipment, request.disruptions, is_current_plan)

    if transit is None:
        status, status_reason = EstimateStatus.TRANSIT_UNKNOWN, unknown_reason
    elif cost.total is None:
        status, status_reason = EstimateStatus.COST_UNKNOWN, cost.unknown_reason
    else:
        status, status_reason = EstimateStatus.ESTIMATED, None

    ready_hour = (request.ready_day - 1) * 24
    return _Estimate(
        profile_id=profile.profile_id,
        mode_class=profile.mode_class,
        is_current_plan=is_current_plan,
        status=status,
        status_reason=status_reason,
        legs=legs,
        tt_rules_applied="transit" not in replaced,
        total_transit_hours=transit,
        transit_basis=transit_basis,
        arrival_day=None if transit is None else request.ready_day + ceil_div(transit, 24),  # TT-09
        arrival_hour_offset=None if transit is None else ready_hour + transit,
        tcu_usage=tcu_usage,
        tcu_usage_unknown_reason=tcu_reason,
        cost=cost,
        not_modelled_notes=notes,
        quote_usage=usage,
        transit_unknown_rule_id=None if "transit" in replaced else timeline.unknown_rule_id,
    )


def _run_kernel(request: _TtceRequest) -> _TtceResult:
    """Estimate every route profile, and report selected modes that have none (spec §9.5, FR-TRN-04)."""
    elements = _check_preconditions(request)
    profiles = sorted(request.route_profiles, key=lambda profile: profile.profile_id)
    alternatives = tuple(_estimate(profile, request, elements) for profile in profiles)
    profiled_modes = {profile.mode_class for profile in request.route_profiles}
    unavailable = tuple(
        _UnavailableMode(
            mode, f"no route profile for mode class {mode} from {request.current_node} to {request.destination_node}"
        )
        for mode in ModeClass
        if mode in request.mode_selection and mode not in profiled_modes
    )
    return _TtceResult(alternatives, unavailable, TTCE_TIME_VERSION, TTCE_COST_VERSION)
