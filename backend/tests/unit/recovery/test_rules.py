"""Recovery Planner rule IDs, version, and candidate-ID ordering (spec §10.7; CLAUDE.md §5; C-11, P-27)."""

from dataclasses import fields, replace

from app.models.common import Basis, CandidateKind
from app.recovery import rules
from app.recovery.evaluate import _CandidateEvaluation
from app.recovery.ranking import _cost_comparability, _rank, _RankingKeys, _sort_key


def test_ranking_rule_ids_are_exactly_the_approved_six_in_order() -> None:
    assert rules.RANKING_RULE_IDS == tuple(f"REC-RANK-0{n}" for n in range(1, 7))


def test_selection_rule_id_and_version() -> None:
    assert rules.REC_SELECT_01 == "REC-SELECT-01"
    assert rules.RECOVERY_PLANNER_VERSION == "recovery-planner-v1"


def test_ranking_rules_map_to_the_ranking_keys_in_precedence_order() -> None:
    assert tuple(rules.RANKING_RULE_KEYS) == rules.RANKING_RULE_IDS
    assert list(rules.RANKING_RULE_KEYS.values()) == [f.name for f in fields(_RankingKeys)]


def evaluation(candidate_id: str, **overrides: object) -> _CandidateEvaluation:
    base = _CandidateEvaluation(
        candidate_id=candidate_id, candidate_kind=CandidateKind.TRANSPORT_ALTERNATIVE, profile_id=candidate_id,
        option_id=None, is_current_plan=False, evaluable=True, not_ranked_reason=None, arrival_day=5,
        inventory_impact=None, prevents_stockout=True, maintains_safety_stock=True, resulting_breach_day=None,
        resulting_stockout_day=None, resulting_total_unmet_demand=0, cost=100, cost_currency="EUR",
        cost_basis=Basis.SIMULATED,
    )
    return replace(base, **overrides)


def ranked_ids(evaluations: list[_CandidateEvaluation]) -> list[str]:
    ranks = _rank(evaluations, _cost_comparability(evaluations))
    return sorted(ranks, key=lambda cid: ranks[cid][1])


def test_each_rule_takes_precedence_over_the_next() -> None:
    # Candidate "Z" wins on rule n; "A" wins on every later rule (including REC-RANK-06, ID order).
    winners = [
        {"prevents_stockout": True},
        {"maintains_safety_stock": True},
        {"resulting_total_unmet_demand": 0},
        {"arrival_day": 3},
        {"cost": 50},
    ]
    losers = [
        {"prevents_stockout": False},
        {"maintains_safety_stock": False},
        {"resulting_total_unmet_demand": 10},
        {"arrival_day": 9},
        {"cost": 500},
    ]
    for n in range(5):
        z = evaluation("Z", **winners[n], **{k: v for later in losers[n + 1:] for k, v in later.items()})
        a = evaluation("A", **losers[n], **{k: v for later in winners[n + 1:] for k, v in later.items()})
        assert ranked_ids([a, z]) == ["Z", "A"], rules.RANKING_RULE_IDS[n]


def test_p27_candidate_ids_order_by_unicode_code_point_not_insertion_or_locale() -> None:
    ids = ["é-opt", "b-opt", "Z-opt", "a-opt", "B-opt", "Å-opt"]
    # Code points: B (66) < Z (90) < a (97) < b (98) < Å (197) < é (233).
    assert ranked_ids([evaluation(i) for i in ids]) == ["B-opt", "Z-opt", "a-opt", "b-opt", "Å-opt", "é-opt"]
    assert ranked_ids([evaluation(i) for i in reversed(ids)]) == ["B-opt", "Z-opt", "a-opt", "b-opt", "Å-opt", "é-opt"]


def test_unknown_arrival_candidates_stay_unranked() -> None:
    unranked = evaluation("C", evaluable=False, arrival_day=None, prevents_stockout=None,
                          maintains_safety_stock=None, resulting_total_unmet_demand=None,
                          not_ranked_reason="transit_unknown")
    ranks = _rank([evaluation("A"), unranked], _cost_comparability([evaluation("A")]))
    assert set(ranks) == {"A"}


def test_sort_key_has_one_component_per_rule_plus_unknown_cost_flag() -> None:
    keys = _RankingKeys(True, True, 0, 1, None, "X")
    assert len(_sort_key(keys)) == len(rules.RANKING_RULE_IDS) + 1  # REC-RANK-05 sorts unknown after known
