"""Candidate evaluation with the Stock-out Clock (FR-REC-02, FR-REC-03).

A transport alternative runs the Clock with its own arrival day as A. A supply
option runs it with the current plan's A plus the option as a receipt on its
arrival day; an option arriving on or after A is ignored by the Clock, so it
cannot prevent the stock-out (EC-REC-04). A candidate whose A is unknown is
never projected (spec §8.1). A transport alternative's A comes from the TTCE,
so it is always a day of at least 1.
"""

from dataclasses import dataclass

from app.engines.stockout.clock import _ClockResult, _run_kernel
from app.models.common import Basis, CandidateKind
from app.recovery.candidates import _CandidateDraft
from app.recovery.inputs import FIELD_INVALID, PlannerContractViolation, _PlannerRequest


@dataclass(frozen=True)
class _CandidateEvaluation:
    candidate_id: str
    candidate_kind: CandidateKind
    profile_id: str | None
    option_id: str | None
    is_current_plan: bool
    evaluable: bool
    not_ranked_reason: str | None  # set when not evaluable
    arrival_day: int | None
    inventory_impact: _ClockResult | None  # None when not evaluable
    prevents_stockout: bool | None
    maintains_safety_stock: bool | None
    resulting_breach_day: int | None
    resulting_stockout_day: int | None
    resulting_total_unmet_demand: int | None
    cost: int | None
    cost_currency: str | None
    cost_basis: Basis | None


def _evaluate(draft: _CandidateDraft, request: _PlannerRequest) -> _CandidateEvaluation:
    impact = None
    if draft.clock_arrival_day is not None and draft.not_evaluable_reason is None:
        receipts = list(request.scheduled_receipts) + ([draft.extra_receipt] if draft.extra_receipt else [])
        result = _run_kernel(
            opening_inventory=request.opening_inventory,
            daily_demand=request.daily_demand,
            safety_stock=request.safety_stock,
            arrival_day=draft.clock_arrival_day,
            receipts=receipts,
        )
        if not isinstance(result, _ClockResult):
            details = "; ".join(f"{error.field}: {error.message}" for error in result)
            raise PlannerContractViolation(FIELD_INVALID, f"candidate {draft.candidate_id}: {details}")
        impact = result
    return _CandidateEvaluation(
        candidate_id=draft.candidate_id,
        candidate_kind=draft.candidate_kind,
        profile_id=draft.profile_id,
        option_id=draft.option_id,
        is_current_plan=draft.is_current_plan,
        evaluable=impact is not None,
        not_ranked_reason=draft.not_evaluable_reason,
        arrival_day=draft.arrival_day,
        inventory_impact=impact,
        prevents_stockout=None if impact is None else impact.prevents_stockout,
        maintains_safety_stock=None if impact is None else impact.maintains_safety_stock,
        resulting_breach_day=None if impact is None else impact.breach_day,
        resulting_stockout_day=None if impact is None else impact.stockout_day,
        resulting_total_unmet_demand=None if impact is None else impact.total_unmet_demand,
        cost=draft.cost,
        cost_currency=draft.cost_currency,
        cost_basis=draft.cost_basis,
    )
