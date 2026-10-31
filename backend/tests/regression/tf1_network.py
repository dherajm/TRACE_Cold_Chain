"""Builds TTCE, Planner, and Compliance kernel inputs for TF-1 (spec §11.2) from tests/fixtures/tf1_network.json.

Network values carry basis `simulated`. Variants are built from V1 with
`dataclasses.replace`, so only the edited inputs differ.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any

from app.compliance.framework import _ComplianceResult, _evaluate, _parse_rule_pack
from app.compliance.inputs import _Carrier, _Excursion, _Node, _SubjectLeg, _Tcu, _TransportSubject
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
from app.models.common import Basis, ChargeBasis, CostCategory, DisruptionKind, LegMode, ModeClass, RegulatoryProfile
from app.recovery.inputs import _PlannerRequest, _SupplyOption
from app.recovery.planner import _plan_candidates, _PlannerResult

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "tf1_network.json"
RULE_PACK_FILE = Path(__file__).resolve().parents[2] / "app" / "compliance" / "rule_packs" / "gdp_cold_chain_demo_v2.json"


@cache
def _raw() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text())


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
    raw = _raw()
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


def compliance(
    request: _TtceRequest,
    ambient_overrides: dict[str, tuple[int, int]] | None = None,
    excursions: tuple[_Excursion, ...] = (),
) -> dict[str, _ComplianceResult]:
    """TTCE, then the Compliance Engine for every route profile (including unranked ones).

    A leg's expected ambient is the season's climate profile for its segment,
    unless the user overrides that segment (V6).
    """
    data = _raw()["compliance"]
    climate = {segment: tuple(rng) for segment, rng in data["climate"][data["season"]].items()}
    climate.update(ambient_overrides or {})
    tcus = {
        tcu_id: _Tcu(tcu_id, *t["product"], *t["ambient"], t["validated_duration_hours"], t["monitoring"])
        for tcu_id, t in data["tcus"].items()
    }
    authorized = set(data["gdp_authorized_nodes"])
    usage = {estimate.profile_id: estimate.tcu_usage for estimate in run(request).alternatives}
    subjects = [
        _TransportSubject(
            candidate_id=profile.profile_id,
            legs=tuple(
                _SubjectLeg(
                    leg_index=index,
                    tcu=tcus.get(leg.tcu_id) if leg.tcu_id is not None else None,
                    carrier=_Carrier(leg.carrier_id, data["carriers"].get(leg.carrier_id)),
                    arrival_node=_Node(leg.to_node, leg.to_node in authorized),
                    handling_hours=leg.arrival_handling_hours,
                    expected_ambient_min_c=climate[leg.segment_id][0],
                    expected_ambient_max_c=climate[leg.segment_id][1],
                )
                for index, leg in enumerate(profile.legs, start=1)
            ),
            tcu_usage=usage[profile.profile_id],
            excursions=excursions,
            shipment_released=data["shipment"]["released"],
            shipment_batch_traceable=data["shipment"]["batch_traceable"],
        )
        for profile in request.route_profiles
    ]
    pack = _parse_rule_pack(json.loads(RULE_PACK_FILE.read_text()))
    return {r.candidate_id: r for r in _evaluate(RegulatoryProfile.GDP_COLD_CHAIN, (pack,), subjects)}


def failing_rules(results: dict[str, _ComplianceResult]) -> dict[str, set[str]]:
    return {cid: {r.rule_id for r in result.rule_results if not r.passed} for cid, result in results.items()}
