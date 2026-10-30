"""Small synthetic networks for TTCE unit tests. Generic IDs only; TF-1 lives in tests/fixtures."""

from typing import Any

from app.engines.ttce.estimate import _Estimate, _run_kernel, _TtceResult
from app.engines.ttce.inputs import (
    _CostItem,
    _Disruption,
    _Element,
    _Leg,
    _PackagingProfile,
    _Quote,
    _RouteProfile,
    _Shipment,
    _TtceRequest,
    _WeatherCondition,
)
from app.models.common import Basis, ChargeBasis, CostCategory, DisruptionKind, LegMode, ModeClass

PACKAGING = _PackagingProfile(units_per_pallet=100, gross_kg_per_pallet=50, pallets_per_container=10)
SHIPMENT = _Shipment(quantity=1000, packaging_profile=PACKAGING)  # 10 pallets, 500 kg, 1 container


def leg(from_node: str = "A", to_node: str = "B", **fields: Any) -> _Leg:
    values: dict[str, Any] = {
        "segment_id": f"S-{from_node}{to_node}", "mode": LegMode.ROAD, "arrival_handling_hours": 0,
        "carrier_id": "CAR-1", "tcu_id": "TCU-1", "travel_hours": 10,
    }
    return _Leg(from_node=from_node, to_node=to_node, **{**values, **fields})


def item(code: str, rate: Any, **fields: Any) -> _CostItem:
    values: dict[str, Any] = {
        "category": CostCategory.FREIGHT, "charge_basis": ChargeBasis.PER_SHIPMENT, "currency": "EUR",
        "basis": Basis.SIMULATED,
    }
    return _CostItem(code=code, rate=rate, **{**values, **fields})


def profile(profile_id: str = "P-1", legs: tuple[_Leg, ...] = (), **fields: Any) -> _RouteProfile:
    legs = legs or (leg(),)
    values: dict[str, Any] = {
        "origin_node": legs[0].from_node, "destination_node": legs[-1].to_node, "mode_class": ModeClass.ROAD,
        "currency": "EUR", "change_fee": 0, "change_fee_basis": Basis.SIMULATED,
    }
    return _RouteProfile(profile_id=profile_id, legs=legs, **{**values, **fields})


def closure(element_id: str, start_day: int, duration_days: Any, disruption_id: str = "") -> _Disruption:
    return _Disruption(disruption_id or f"CL-{element_id}-{start_day}", DisruptionKind.CLOSURE, element_id, start_day, duration_days)


def restriction(element_id: str, start_day: int, duration_days: Any, pct: int, disruption_id: str = "") -> _Disruption:
    return _Disruption(
        disruption_id or f"CAP-{element_id}-{start_day}", DisruptionKind.CAPACITY_RESTRICTION, element_id,
        start_day, duration_days, capacity_pct=pct,
    )


def weather(element_id: str, start_day: int, duration_days: int, condition_code: str = "severe_storm") -> _WeatherCondition:
    return _WeatherCondition(element_id, start_day, duration_days, condition_code)


def quote(profile_id: str = "P-1", **fields: Any) -> _Quote:
    values: dict[str, Any] = {
        "quote_id": "Q-1", "validity": (1, 10), "total_amount": 5000, "currency": "EUR", "basis": Basis.USER_PROVIDED,
    }
    return _Quote(profile_id=profile_id, **{**values, **fields})


def request(
    profiles: tuple[_RouteProfile, ...] | None = None,
    elements: tuple[_Element, ...] = (),
    **fields: Any,
) -> _TtceRequest:
    """Every node and segment the legs reference exists; `elements` replaces any by ID (for delay tables)."""
    profiles = profiles if profiles is not None else (profile(),)
    first = profiles[0] if profiles else None
    given = {element.element_id: element for element in elements}
    node_ids = sorted({n for p in profiles for lg in p.legs for n in (lg.from_node, lg.to_node)} | set(fields.pop("extra_nodes", ())))
    segment_ids = sorted({lg.segment_id for p in profiles for lg in p.legs})
    values: dict[str, Any] = {
        "ready_day": 1,
        "current_node": first.origin_node if first else "A",
        "destination_node": first.destination_node if first else "B",
        "current_plan_profile_id": None,
        "mode_selection": tuple(ModeClass),
        "excluded_profile_ids": (),
        "nodes": tuple(given.get(n, _Element(n)) for n in node_ids),
        "segments": tuple(given.get(s, _Element(s)) for s in segment_ids),
        "disruptions": (),
        "weather_conditions": (),
        "shipment": SHIPMENT,
        "quotes": (),
    }
    return _TtceRequest(route_profiles=profiles, **{**values, **fields})


def run(**fields: Any) -> _TtceResult:
    return _run_kernel(request(**fields))


def only(**fields: Any) -> _Estimate:
    """The single estimate of a one-profile request."""
    (estimate,) = run(**fields).alternatives
    return estimate
