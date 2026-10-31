"""Planner inputs for unit tests. Generic IDs only; the insulin and TF-1 fixtures are in tests/regression."""

from typing import Any

from app.engines.ttce.cost import _CostBreakdown
from app.engines.ttce.estimate import _Estimate
from app.engines.ttce.rules import EXCLUDED_COST_ITEMS
from app.models.common import Basis, EstimateStatus, ModeClass, OptionType
from app.recovery.inputs import _PlannerRequest, _SupplyOption
from app.recovery.planner import _plan_candidates, _PlannerResult, _RankedCandidate
from app.recovery.ranking import _RankingKeys

# Opening 1,000, demand 100/day, safety stock 200: stock-out from Day 11 without help.
INVENTORY = {"opening_inventory": 1000, "daily_demand": 100, "safety_stock": 200}


def estimate(
    profile_id: str,
    arrival_day: int | None,
    *,
    status: EstimateStatus = EstimateStatus.ESTIMATED,
    cost: int | None = 1000,
    currency: str = "EUR",
    is_current_plan: bool = False,
) -> _Estimate:
    """A TTCE estimate with just the fields the Planner reads."""
    excluded = status == EstimateStatus.EXCLUDED
    known = arrival_day is not None
    hours = None if arrival_day is None else (arrival_day - 1) * 24
    return _Estimate(
        profile_id=profile_id,
        mode_class=ModeClass.ROAD,
        is_current_plan=is_current_plan,
        status=status,
        status_reason=None if status == EstimateStatus.ESTIMATED else f"{status} for test",
        legs=(),
        tt_rules_applied=True,
        total_transit_hours=hours,
        transit_basis=None if excluded else (Basis.DERIVED if known else Basis.UNKNOWN),
        arrival_day=arrival_day,
        arrival_hour_offset=hours,
        tcu_usage=None,
        tcu_usage_unknown_reason=None,
        cost=None if excluded else _CostBreakdown(
            charge_quantities=None,
            items=(),
            currency=currency if cost is not None else None,
            total=cost,
            total_basis=Basis.DERIVED if cost is not None else Basis.UNKNOWN,
            unknown_reason=None if cost is not None else "rate unknown",
            excluded_items=EXCLUDED_COST_ITEMS,
            quote_id=None,
        ),
        not_modelled_notes=(),
        quote_usage=None,
    )


def option(option_id: str, quantity: int, arrival_day: int, cost: Any = "unknown", **fields: Any) -> _SupplyOption:
    values: dict[str, Any] = {"option_type": OptionType.EXPEDITE, "cost_basis": Basis.USER_PROVIDED}
    return _SupplyOption(option_id=option_id, quantity=quantity, arrival_day=arrival_day, cost=cost, **{**values, **fields})


def request(
    estimates: tuple[_Estimate, ...] = (),
    options: tuple[_SupplyOption, ...] = (),
    baseline_arrival_day: int | None = 15,
    **fields: Any,
) -> _PlannerRequest:
    values: dict[str, Any] = {
        **INVENTORY,
        "baseline_arrival_unknown_reason": None if baseline_arrival_day is not None else "closure of unknown duration",
        "scheduled_receipts": (),
    }
    return _PlannerRequest(
        baseline_arrival_day=baseline_arrival_day,
        transport_estimates=estimates,
        supply_options=options,
        **{**values, **fields},
    )


def plan(**fields: Any) -> _PlannerResult:
    return _plan_candidates(request(**fields))


def by_id(result: _PlannerResult) -> dict[str, _RankedCandidate]:
    return {c.evaluation.candidate_id: c for c in result.candidates}


def ranks(result: _PlannerResult) -> dict[str, int | None]:
    return {c.evaluation.candidate_id: c.rank for c in result.candidates}


def keys_of(candidate: _RankedCandidate) -> _RankingKeys:
    assert candidate.ranking_keys is not None
    return candidate.ranking_keys
