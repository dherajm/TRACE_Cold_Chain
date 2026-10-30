"""Recovery Planner candidates (FR-REC-01; CLAUDE.md §5).

Candidates come only from TTCE transport alternatives and from supplied
supply options; nothing is invented. Candidate IDs are the route profile ID or
the option ID (P-26, Technical Design default); a duplicate is a contract
violation. Modes with no route profile have no ID and stay in the TTCE's
unavailable modes, not here.
"""

from dataclasses import dataclass

from app.engines.ttce.estimate import _Estimate
from app.models.common import Basis, CandidateKind, EstimateStatus
from app.recovery.inputs import (
    PLANNER_DUPLICATE_CANDIDATE_ID,
    UNKNOWN,
    PlannerContractViolation,
    _PlannerRequest,
    _SupplyOption,
)


@dataclass(frozen=True)
class _CandidateDraft:
    candidate_id: str
    candidate_kind: CandidateKind
    profile_id: str | None
    option_id: str | None
    is_current_plan: bool
    arrival_day: int | None  # ranking key 4: the alternative's A, or the option's arrival
    clock_arrival_day: int | None  # the A the Clock projects to; None when not evaluable
    extra_receipt: tuple[int, int] | None  # a supply option's (arrival day, quantity)
    not_evaluable_reason: str | None
    cost: int | None
    cost_currency: str | None
    cost_basis: Basis | None  # None when excluded (no estimate was made)


def _transport_draft(estimate: _Estimate) -> _CandidateDraft:
    if estimate.status in (EstimateStatus.EXCLUDED, EstimateStatus.TRANSIT_UNKNOWN):
        reason: str | None = f"{estimate.status}: {estimate.status_reason}"
    else:
        reason = None
    cost = estimate.cost
    return _CandidateDraft(
        candidate_id=estimate.profile_id,
        candidate_kind=CandidateKind.TRANSPORT_ALTERNATIVE,
        profile_id=estimate.profile_id,
        option_id=None,
        is_current_plan=estimate.is_current_plan,
        arrival_day=estimate.arrival_day,
        clock_arrival_day=None if reason else estimate.arrival_day,
        extra_receipt=None,
        not_evaluable_reason=reason,
        cost=None if cost is None else cost.total,
        cost_currency=None if cost is None or cost.total is None else cost.currency,
        cost_basis=None if cost is None else cost.total_basis,
    )


def _supply_draft(option: _SupplyOption, request: _PlannerRequest) -> _CandidateDraft:
    """Evaluated as an extra receipt against the current plan's A (FR-REC-02, FR-TRN-05)."""
    arrival = request.baseline_arrival_day
    amount, currency = (None, None) if option.cost == UNKNOWN else option.cost
    return _CandidateDraft(
        candidate_id=option.option_id,
        candidate_kind=CandidateKind.SUPPLY_OPTION,
        profile_id=None,
        option_id=option.option_id,
        is_current_plan=False,
        arrival_day=option.arrival_day,
        clock_arrival_day=arrival,
        extra_receipt=(option.arrival_day, option.quantity),
        not_evaluable_reason=None if arrival is not None else (
            f"not evaluable: the current plan's arrival is unknown ({request.baseline_arrival_unknown_reason})"
        ),
        cost=amount,
        cost_currency=currency,
        cost_basis=Basis.UNKNOWN if amount is None else option.cost_basis,
    )


def _build_candidates(request: _PlannerRequest) -> tuple[_CandidateDraft, ...]:
    drafts = tuple(_transport_draft(estimate) for estimate in request.transport_estimates) + tuple(
        _supply_draft(option, request) for option in request.supply_options
    )
    seen: set[str] = set()
    for draft in drafts:
        if draft.candidate_id in seen:
            raise PlannerContractViolation(PLANNER_DUPLICATE_CANDIDATE_ID, f"duplicate candidate ID {draft.candidate_id}")
        seen.add(draft.candidate_id)
    return drafts
