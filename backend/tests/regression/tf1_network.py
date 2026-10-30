"""Builds TTCE and Planner kernel inputs for TF-1 (spec §11.2) from tests/fixtures/tf1_network.json.

Network values carry basis `simulated`. Variants are built from V1 with
`dataclasses.replace`, so only the edited inputs differ.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any

from app.engines.ttce.estimate import _Estimate, _run_kernel, _TtceResult
from app.engines.ttce.inputs import (
    _CapacityThreshold,
    _CostItem,
    _Disruption,
    _Element,
    _Leg,
    _PackagingProfile,
    _RouteProfile,
    _Shipment,
    _TtceRequest,
    _WeatherDelay,
)
from app.models.common import Basis, ChargeBasis, CostCategory, DisruptionKind, LegMode, ModeClass
from app.recovery.inputs import _PlannerRequest, _SupplyOption
from app.recovery.planner import _plan_candidates, _PlannerResult

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "tf1_network.json"


def _element(raw: dict[str, Any]) -> _Element:
    capacity = raw.get("capacity_delay_table")
    weather = raw.get("weather_delay_table")
    return _Element(
        element_id=raw["element_id"],
        capacity_delay_table=None if capacity is None else tuple(
            _CapacityThreshold(row["min_pct"], row["added_hours"]) for row in capacity
        ),
        weather_delay_table=None if weather is None else tuple(
            _WeatherDelay(LegMode(row["mode"]), row["condition_code"], row["added_hours"]) for row in weather
        ),
    )


def _cost_item(raw: dict[str, Any]) -> _CostItem:
    return _CostItem(
        code=raw["code"],
        category=CostCategory(raw["category"]),
        charge_basis=ChargeBasis(raw["charge_basis"]),
        rate=raw["rate"],
        currency="EUR",
        basis=Basis.SIMULATED,
        pct_of_codes=tuple(raw.get("pct_of_codes", ())),
        condition=raw.get("condition", "always"),
    )


def _leg(raw: dict[str, Any]) -> _Leg:
    return _Leg(
        from_node=raw["from_node"],
        to_node=raw["to_node"],
        segment_id=raw["segment_id"],
        mode=LegMode(raw["mode"]),
        arrival_handling_hours=raw["arrival_handling_hours"],
        carrier_id=raw["carrier_id"],
        tcu_id=raw["tcu_id"],
        travel_hours=raw["travel_hours"],
        cost_items=tuple(_cost_item(item) for item in raw["cost_items"]),
    )


@cache
def tf1_v1_request() -> _TtceRequest:
    """TF-1 V1 with every mode class selected, so road is reported unavailable (AC-28)."""
    raw = json.loads(FIXTURE.read_text())
    packaging = raw["shipment"]["packaging_profile"]
    return _TtceRequest(
        ready_day=raw["ready_day"],
        current_node=raw["current_node"],
        destination_node=raw["destination_node"],
        route_profiles=tuple(
            _RouteProfile(
                profile_id=p["profile_id"],
                origin_node=raw["current_node"],
                destination_node=raw["destination_node"],
                mode_class=ModeClass(p["mode_class"]),
                legs=tuple(_leg(leg) for leg in p["legs"]),
                currency=p["currency"],
                change_fee=p["change_fee"],
                change_fee_basis=Basis.SIMULATED,
            )
            for p in raw["route_profiles"]
        ),
        current_plan_profile_id=raw["current_plan_profile_id"],
        mode_selection=tuple(ModeClass),
        excluded_profile_ids=(),
        nodes=tuple(_element(node) for node in raw["nodes"]),
        segments=tuple(_element(segment) for segment in raw["segments"]),
        disruptions=tuple(
            _Disruption(d["disruption_id"], DisruptionKind(d["kind"]), d["element_id"], d["start_day"], d["duration_days"])
            for d in raw["disruptions"]
        ),
        weather_conditions=(),
        shipment=_Shipment(raw["shipment"]["quantity"], _PackagingProfile(**packaging)),
        quotes=(),
    )


def red_sea_closure(duration_days: Any) -> _Disruption:
    (closure,) = tf1_v1_request().disruptions
    return _Disruption(closure.disruption_id, closure.kind, closure.element_id, closure.start_day, duration_days)


def estimates(request: _TtceRequest) -> dict[str, _Estimate]:
    return {estimate.profile_id: estimate for estimate in run(request).alternatives}


def run(request: _TtceRequest) -> _TtceResult:
    return _run_kernel(request)


def plan(
    request: _TtceRequest, supply_options: tuple[_SupplyOption, ...] = (), new_arrival_day: int | None = None
) -> _PlannerResult:
    """TTCE, then the Planner, with TF-1 destination inventory (opening 6,000, demand 500, safety stock 1,000).

    The current plan's arrival is the TTCE estimate for the current plan, or a
    direct `new_arrival_day` when the plan has no route profile (FR-TRN-03, V14).
    """
    ttce = run(request)
    if new_arrival_day is not None:
        baseline, reason = new_arrival_day, None
    else:
        current = next(e for e in ttce.alternatives if e.is_current_plan)
        baseline, reason = current.arrival_day, current.status_reason
    return _plan_candidates(
        _PlannerRequest(
            baseline_arrival_day=baseline,
            baseline_arrival_unknown_reason=None if baseline is not None else reason,
            opening_inventory=6000,
            daily_demand=500,
            safety_stock=1000,
            scheduled_receipts=(),
            transport_estimates=ttce.alternatives,
            supply_options=supply_options,
        )
    )


def ranks(result: _PlannerResult) -> dict[str, int | None]:
    return {c.evaluation.candidate_id: c.rank for c in result.candidates}
