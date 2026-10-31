"""Deterministic ranking (FR-REC-04, FR-REC-05, FR-REC-07; spec §9.4; CLAUDE.md §5).

Keys, in order: (1) prevents stock-out first; (2) maintains safety stock
first; (3) lower total unmet demand before arrival; (4) earlier arrival day;
(5) lower cost, unknown after every known cost; (6) candidate ID ascending, by
Unicode code point (P-27, owner-confirmed). Rule IDs REC-RANK-01 to REC-RANK-06
are in app.recovery.rules (RANKING_RULE_KEYS maps them to these keys). Ranking happens before
compliance and never removes a candidate; candidates that cannot be evaluated
are listed with no rank.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.recovery.evaluate import _CandidateEvaluation

NOT_COMPARABLE_NOTE = "costs not comparable: multiple currencies; no conversion in MVP"


@dataclass(frozen=True)
class _CostComparability:
    comparable: bool
    currencies: tuple[str, ...]  # currencies of the known costs among ranked candidates
    note: str | None


@dataclass(frozen=True)
class _RankingKeys:
    k1_prevents_stockout: bool
    k2_maintains_safety_stock: bool
    k3_total_unmet: int
    k4_arrival_day: int
    k5_cost: int | None  # None: unknown, or not comparable across currencies
    k6_candidate_id: str


def _cost_comparability(evaluations: Sequence[_CandidateEvaluation]) -> _CostComparability:
    """Spec §9.4: costs are compared only when every ranked candidate's known cost shares one currency."""
    currencies = tuple(sorted({e.cost_currency for e in evaluations if e.evaluable and e.cost_currency is not None}))
    comparable = len(currencies) <= 1
    return _CostComparability(comparable, currencies, None if comparable else NOT_COMPARABLE_NOTE)


def _ranking_keys(evaluation: _CandidateEvaluation, comparability: _CostComparability) -> _RankingKeys:
    assert evaluation.evaluable and evaluation.arrival_day is not None
    assert evaluation.prevents_stockout is not None and evaluation.maintains_safety_stock is not None
    assert evaluation.resulting_total_unmet_demand is not None
    return _RankingKeys(
        k1_prevents_stockout=evaluation.prevents_stockout,
        k2_maintains_safety_stock=evaluation.maintains_safety_stock,
        k3_total_unmet=evaluation.resulting_total_unmet_demand,
        k4_arrival_day=evaluation.arrival_day,
        k5_cost=evaluation.cost if comparability.comparable else None,
        k6_candidate_id=evaluation.candidate_id,
    )


def _sort_key(keys: _RankingKeys) -> tuple[bool, bool, int, int, bool, int, str]:
    return (
        not keys.k1_prevents_stockout,
        not keys.k2_maintains_safety_stock,
        keys.k3_total_unmet,
        keys.k4_arrival_day,
        keys.k5_cost is None,
        keys.k5_cost or 0,
        keys.k6_candidate_id,
    )


def _rank(
    evaluations: Sequence[_CandidateEvaluation], comparability: _CostComparability
) -> dict[str, tuple[_RankingKeys, int]]:
    """Ranking keys and 1-based rank for every evaluable candidate, by candidate ID."""
    keyed = [_ranking_keys(e, comparability) for e in evaluations if e.evaluable]
    ordered = sorted(keyed, key=_sort_key)
    return {keys.k6_candidate_id: (keys, rank) for rank, keys in enumerate(ordered, start=1)}
