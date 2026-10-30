"""Recovery Planner entry point (FR-REC-01 to FR-REC-07; contracts §6; Technical Design §6.3).

Pure: no I/O, clock reads, or randomness. It builds candidates, evaluates each
with the Stock-out Clock, and ranks them. It does not evaluate compliance or
choose the recommendation; the orchestrator does that after compliance.

Only the numerical kernel is implemented. The contract-facing
`plan_candidates(PlannerRequest, TraceBuilder) -> PlannerResult` is not: its
outputs need a `source` assignment for TRACE-computed values (C-10), and
Clock-derived values have no rule IDs for their trace entries (C-08). Until
then the result is a private structure that must not be serialized,
persisted, or passed across a component boundary (Technical Design §5.3).
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.recovery.candidates import _build_candidates
from app.recovery.evaluate import _CandidateEvaluation, _evaluate
from app.recovery.inputs import FIELD_INVALID, UNKNOWN, PlannerContractViolation, _PlannerRequest
from app.recovery.ranking import _CostComparability, _cost_comparability, _rank, _RankingKeys

PlannerStatus = Literal["candidates_present", "no_candidates"]


@dataclass(frozen=True)
class _RankedCandidate:
    evaluation: _CandidateEvaluation
    ranking_keys: _RankingKeys | None  # recorded for traceability (FR-TRC-02); None when not ranked
    rank: int | None  # 1-based; None when not evaluable


@dataclass(frozen=True)
class _PlannerResult:
    status: PlannerStatus  # no_candidates is not an error (FR-REC-06)
    candidates: tuple[_RankedCandidate, ...]  # every candidate, ordered by candidate ID (P-21)
    cost_comparability: _CostComparability


def _require_int(value: object, minimum: int, field: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise PlannerContractViolation(FIELD_INVALID, f"{field} must be an integer of at least {minimum}")


def _check_request(request: _PlannerRequest) -> None:
    """Every input is valid up front, even one no candidate evaluation would read (contracts §6.6).

    The current plan's A is a known day ≥ 1, or unknown with a reason (spec §8.1, FR-TRN-05).
    """
    arrival, reason = request.baseline_arrival_day, request.baseline_arrival_unknown_reason
    if arrival is None:
        if not reason or not reason.strip():
            raise PlannerContractViolation(FIELD_INVALID, "an unknown current-plan arrival needs a reason")
    else:
        _require_int(arrival, 1, "the current-plan arrival day")
        if reason is not None:
            raise PlannerContractViolation(FIELD_INVALID, "a known current-plan arrival takes no unknown reason")
    for field in ("opening_inventory", "daily_demand", "safety_stock"):
        _require_int(getattr(request, field), 0, field)
    for index, (day, quantity) in enumerate(request.scheduled_receipts):
        _require_int(day, 1, f"scheduled_receipts.{index}.day")
        _require_int(quantity, 0, f"scheduled_receipts.{index}.quantity")
    for option in request.supply_options:
        _require_int(option.quantity, 0, f"{option.option_id} quantity")
        _require_int(option.arrival_day, 1, f"{option.option_id} arrival_day")
        if option.cost != UNKNOWN:
            amount, currency = option.cost
            _require_int(amount, 0, f"{option.option_id} cost")
            if not (isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency)):
                # Three-letter uppercase pattern (P-04, Technical Design default).
                raise PlannerContractViolation(FIELD_INVALID, f"{option.option_id} cost currency must be an ISO 4217 code")


def _plan_candidates(request: _PlannerRequest) -> _PlannerResult:
    _check_request(request)
    evaluations = [_evaluate(draft, request) for draft in _build_candidates(request)]
    comparability = _cost_comparability(evaluations)
    ranks = _rank(evaluations, comparability)
    candidates = tuple(
        _RankedCandidate(e, *ranks.get(e.candidate_id, (None, None)))
        for e in sorted(evaluations, key=lambda e: e.candidate_id)
    )
    return _PlannerResult("candidates_present" if candidates else "no_candidates", candidates, comparability)
