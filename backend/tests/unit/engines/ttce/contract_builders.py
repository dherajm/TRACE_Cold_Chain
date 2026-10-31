"""Lift kernel TTCE requests into contract `TtceRequest`s, and run the full contract path.

Every input gets its own reference: scenario values are facts, profiles and
network elements are profile-parameter records, disruptions and weather
conditions are fact records, quotes are quote records. Sources default to
`simulated` (the fixtures are simulated) and can be overridden per record ID.
"""

from collections.abc import Mapping
from typing import Any

from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.engines.ttce.boundary import run_ttce_request, ttce_input_sources, ttce_result
from app.engines.ttce.estimate import _TtceResult
from app.engines.ttce.inputs import UNKNOWN, _TtceRequest
from app.engines.ttce.rules import TTCE_RULE_TABLES
from app.engines.ttce.trace import ttce_trace_drafts
from app.models.common import Basis, Source
from app.models.transport import TtceResult
from app.models.ttce_request import TtceRequest
from app.recovery.rules import RECOVERY_RULE_TABLE
from app.traces.builder import Trace, build_trace
from app.traces.registry import compose_rule_versions
from tests.unit.traces.test_registry import versions

PREFIX = "/analyzer_output/transport_estimates"
REGISTRY = compose_rule_versions((*TTCE_RULE_TABLES, CLOCK_RULE_TABLE, RECOVERY_RULE_TABLE), versions=versions())


def _basis(source: Source) -> Basis:
    return Basis.SIMULATED if source == Source.SIMULATED else Basis.USER_PROVIDED


def lift(request: _TtceRequest, sources: Mapping[str, Source] | None = None) -> TtceRequest:
    given = dict(sources or {})

    def source(ref_id: str) -> Source:
        return given.get(ref_id, Source.SIMULATED)

    def iv(value: Any, kind: str, ref_id: str, path: str | None = None, basis: Basis | None = None) -> dict[str, Any]:
        src = source(ref_id)
        return {"value": value, "basis": (basis or _basis(src)).value, "source": src.value,
                "ref": {"kind": kind, "id": ref_id, "path": path}, "supporting_inputs": [], "assumption_kind": None,
                "rationale": None, "evidence_ids": []}

    def record(kind: str, ref_id: str, basis: Basis | None = None) -> dict[str, Any]:
        src = source(ref_id)
        return {"ref": {"kind": kind, "id": ref_id, "path": None}, "basis": (basis or _basis(src)).value,
                "source": src.value}

    def element(e: Any) -> dict[str, Any]:
        return {**record("profile_parameter", e.element_id), "element_id": e.element_id,
                "capacity_delay_table": None if e.capacity_delay_table is None else [
                    {"min_pct": t.min_pct, "added_hours": t.added_hours} for t in e.capacity_delay_table],
                "weather_delay_table": None if e.weather_delay_table is None else [
                    {"mode": w.mode.value, "condition_code": w.condition_code, "added_hours": w.added_hours}
                    for w in e.weather_delay_table]}

    def profile(p: Any) -> dict[str, Any]:
        pid = p.profile_id
        legs = []
        for i, leg in enumerate(p.legs):
            def leg_iv(name: str, value: Any) -> dict[str, Any] | None:
                return None if value is None else iv(value, "profile_parameter", pid, f"/legs/{i}/{name}")
            legs.append({
                "from_node": leg.from_node, "to_node": leg.to_node, "segment_id": leg.segment_id, "mode": leg.mode.value,
                "carrier_id": leg.carrier_id, "tcu_id": leg.tcu_id, "travel_hours": leg_iv("travel_hours", leg.travel_hours),
                "distance_km": leg_iv("distance_km", leg.distance_km),
                "planning_speed_kmh": leg_iv("planning_speed_kmh", leg.planning_speed_kmh),
                "arrival_handling_hours": leg_iv("arrival_handling_hours", leg.arrival_handling_hours),
                "cost_items": [
                    {"code": c.code, "category": c.category.value, "charge_basis": c.charge_basis.value,
                     "rate": iv(c.rate, "profile_parameter", pid, f"/legs/{i}/cost_items/{j}/rate", c.basis),
                     "currency": c.currency, "pct_of_codes": list(c.pct_of_codes), "condition": c.condition}
                    for j, c in enumerate(leg.cost_items)],
            })
        return {**record("profile_parameter", pid), "profile_id": pid, "origin_node": p.origin_node,
                "destination_node": p.destination_node, "mode_class": p.mode_class.value, "legs": legs,
                "currency": p.currency,
                "change_fee": iv(p.change_fee, "profile_parameter", pid, "/change_fee", p.change_fee_basis)}

    shipment = request.shipment
    assert shipment is not None, "a route plan carries its shipment (D3); use UNKNOWN values for an unknown one"
    data: dict[str, Any] = {
        "ready_day": iv(request.ready_day, "fact", "f-ready_day"),
        "current_node": iv(request.current_node, "fact", "f-current_node"),
        "destination_node": iv(request.destination_node, "fact", "f-destination_node"),
        "route_profiles": [profile(p) for p in request.route_profiles],
        "current_plan_profile_id": None if request.current_plan_profile_id is None else iv(
            request.current_plan_profile_id, "fact", "f-current_plan"),
        "mode_selection": iv([m.value for m in request.mode_selection], "fact", "f-mode_selection"),
        "excluded_profile_ids": iv(list(request.excluded_profile_ids), "fact", "f-excluded_profiles"),
        "nodes": [element(n) for n in request.nodes],
        "segments": [element(s) for s in request.segments],
        "disruptions": [
            {**record("fact", d.disruption_id), "disruption_id": d.disruption_id, "kind": d.kind.value,
             "element_id": d.element_id, "start_day": iv(d.start_day, "fact", d.disruption_id, "/start_day"),
             "duration_days": iv(d.duration_days, "fact", d.disruption_id, "/duration_days"),
             "capacity_pct": None if d.capacity_pct is None else iv(d.capacity_pct, "fact", d.disruption_id, "/capacity_pct")}
            for d in request.disruptions],
        "weather_conditions": [
            {**record("fact", f"weather-{i}"), "element_id": c.element_id, "condition_code": c.condition_code,
             "start_day": iv(c.start_day, "fact", f"weather-{i}", "/start_day"),
             "duration_days": iv(c.duration_days, "fact", f"weather-{i}", "/duration_days")}
            for i, c in enumerate(request.weather_conditions)],
        "shipment": {
            "quantity": iv(shipment.quantity, "fact", "f-shipment", "/quantity"),
            "packaging_profile": iv(UNKNOWN if shipment.packaging_profile == UNKNOWN else {
                "units_per_pallet": shipment.packaging_profile.units_per_pallet,  # type: ignore[union-attr]
                "gross_kg_per_pallet": shipment.packaging_profile.gross_kg_per_pallet,  # type: ignore[union-attr]
                "pallets_per_container": shipment.packaging_profile.pallets_per_container,  # type: ignore[union-attr]
            }, "fact", "f-shipment", "/packaging_profile")},
        "quotes": [
            {**record("quote", q.quote_id, q.basis), "quote_id": q.quote_id, "profile_id": q.profile_id,
             "validity": iv(UNKNOWN if q.validity == UNKNOWN else {"valid_from_day": q.validity[0],
                                                                  "valid_until_day": q.validity[1]},
                            "quote", q.quote_id, "/validity", q.basis),
             "total_amount": iv({"amount_minor": q.total_amount, "currency": q.currency}, "quote", q.quote_id,
                                "/total_amount", q.basis),
             "quoted_transit_hours": None if q.quoted_transit_hours is None else iv(
                 q.quoted_transit_hours, "quote", q.quote_id, "/quoted_transit_hours", q.basis)}
            for q in request.quotes],
        "analysis_start_date": None,
    }
    return TtceRequest.model_validate(data)


def contract_run(request: TtceRequest, prefix: str = PREFIX) -> tuple[_TtceResult, Trace, TtceResult]:
    result = run_ttce_request(request)
    trace = build_trace(ttce_trace_drafts(request, result, prefix=prefix), rule_versions=REGISTRY,
                        input_sources=ttce_input_sources(request))
    return result, trace, ttce_result(request, result, trace.by_output_ref, prefix=prefix)
