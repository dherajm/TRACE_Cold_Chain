"""Recovery Planner ranking (FR-REC-04 to FR-REC-07; spec §9.4; CLAUDE.md §5; EC-REC-01, EC-REC-03, EC-REC-05).

Inventory for every case: opening 1,000, demand 100/day, safety stock 200.
Arriving by Day 9 prevents the stock-out and keeps safety stock; Day 11
prevents the stock-out but breaches safety stock; later arrivals leave
unmet demand that grows with the arrival day.
"""

from app.models.common import EstimateStatus
from app.recovery.ranking import NOT_COMPARABLE_NOTE
from tests.unit.recovery.builders import by_id, estimate, keys_of, option, plan, ranks


def test_key1_prevents_stockout_ranks_first() -> None:
    # ALT-LATE fails k1 although it is cheaper.
    result = plan(estimates=(estimate("ALT-LATE", 13, cost=1), estimate("ALT-ON-TIME", 11, cost=999)))
    assert ranks(result) == {"ALT-LATE": 2, "ALT-ON-TIME": 1}


def test_key2_maintains_safety_stock_ranks_before_key3_and_key4() -> None:
    # Both prevent the stock-out; only ALT-SAFE keeps safety stock, though it arrives later in the alphabet.
    result = plan(estimates=(estimate("ALT-A-BREACH", 11), estimate("ALT-SAFE", 9)))
    assert by_id(result)["ALT-A-BREACH"].evaluation.maintains_safety_stock is False
    assert ranks(result) == {"ALT-A-BREACH": 2, "ALT-SAFE": 1}


def test_key3_lower_unmet_demand_before_earlier_arrival() -> None:
    # Option arrives earlier but leaves more unmet demand than the transport alternative.
    result = plan(
        estimates=(estimate("ALT-1", 13),),  # unmet 200
        options=(option("OPT-1", 50, 2),),  # baseline A 15: unmet 400 - 50 = 350
        baseline_arrival_day=15,
    )
    assert by_id(result)["OPT-1"].evaluation.resulting_total_unmet_demand == 350
    assert ranks(result) == {"ALT-1": 1, "OPT-1": 2}


def test_key4_earlier_arrival_breaks_a_tie_on_keys_1_to_3() -> None:
    result = plan(estimates=(estimate("ALT-A", 8, cost=1), estimate("ALT-B", 6, cost=999)))
    assert ranks(result) == {"ALT-A": 2, "ALT-B": 1}


def test_key5_lower_cost_breaks_a_tie_on_keys_1_to_4() -> None:
    result = plan(estimates=(estimate("ALT-A", 6, cost=900), estimate("ALT-B", 6, cost=100)))
    assert ranks(result) == {"ALT-A": 2, "ALT-B": 1}


def test_ec_rec_05_unknown_cost_ranks_after_known_cost() -> None:
    result = plan(
        estimates=(estimate("ALT-A", 6, status=EstimateStatus.COST_UNKNOWN, cost=None), estimate("ALT-B", 6, cost=10**9)),
    )
    assert ranks(result) == {"ALT-A": 2, "ALT-B": 1}
    assert keys_of(by_id(result)["ALT-A"]).k5_cost is None


def test_ec_rec_03_full_tie_falls_back_to_candidate_id() -> None:
    result = plan(estimates=(estimate("ALT-B", 6), estimate("ALT-A", 6)))
    assert ranks(result) == {"ALT-A": 1, "ALT-B": 2}


def test_candidate_id_order_is_unicode_code_point() -> None:
    # Code point order puts uppercase before lowercase ("Z" < "a").
    result = plan(estimates=(estimate("a-alt", 6), estimate("Z-alt", 6)))
    assert ranks(result) == {"Z-alt": 1, "a-alt": 2}


def test_ranking_keys_are_recorded() -> None:
    keys = keys_of(by_id(plan(estimates=(estimate("ALT-1", 13, cost=700),)))["ALT-1"])
    assert (keys.k1_prevents_stockout, keys.k2_maintains_safety_stock, keys.k3_total_unmet,
            keys.k4_arrival_day, keys.k5_cost, keys.k6_candidate_id) == (False, False, 200, 13, 700, "ALT-1")


def test_current_plan_is_ranked_like_any_other_candidate() -> None:
    result = plan(estimates=(estimate("ALT-CUR", 20, is_current_plan=True), estimate("ALT-1", 6)))
    assert ranks(result) == {"ALT-1": 1, "ALT-CUR": 2}
    assert by_id(result)["ALT-CUR"].evaluation.is_current_plan is True


def test_transport_alternatives_and_supply_options_are_ranked_together() -> None:
    result = plan(estimates=(estimate("ALT-1", 13),), options=(option("OPT-1", 1000, 5),), baseline_arrival_day=13)
    assert ranks(result) == {"ALT-1": 2, "OPT-1": 1}


def test_ec_ttc_09_multiple_currencies_make_cost_unknown_for_ranking() -> None:
    result = plan(estimates=(estimate("ALT-A", 6, cost=100, currency="EUR"), estimate("ALT-B", 6, cost=1, currency="USD")))
    comparability = result.cost_comparability
    assert (comparability.comparable, comparability.currencies, comparability.note) == (False, ("EUR", "USD"), NOT_COMPARABLE_NOTE)
    assert all(keys_of(c).k5_cost is None for c in result.candidates)
    assert ranks(result) == {"ALT-A": 1, "ALT-B": 2}  # falls through to the candidate ID
    assert by_id(result)["ALT-B"].evaluation.cost == 1  # the candidate's own cost is still reported


def test_unranked_candidates_do_not_affect_cost_comparability() -> None:
    result = plan(
        estimates=(estimate("ALT-A", 6, cost=100), estimate("ALT-X", None, status=EstimateStatus.TRANSIT_UNKNOWN, cost=5, currency="USD")),
    )
    assert result.cost_comparability.comparable is True and result.cost_comparability.note is None


def test_ec_rec_01_no_candidates_is_not_an_error() -> None:
    result = plan()
    assert (result.status, result.candidates) == ("no_candidates", ())


def test_all_candidates_unranked_still_reports_candidates_present() -> None:
    result = plan(estimates=(estimate("ALT-1", None, status=EstimateStatus.TRANSIT_UNKNOWN),))
    assert result.status == "candidates_present" and ranks(result) == {"ALT-1": None}


def test_ranking_never_removes_a_candidate_and_output_is_ordered_by_id() -> None:
    result = plan(
        estimates=(estimate("ALT-B", 13), estimate("ALT-X", None, status=EstimateStatus.EXCLUDED), estimate("ALT-A", 6)),
        options=(option("OPT-1", 10, 3),),
    )
    assert [c.evaluation.candidate_id for c in result.candidates] == ["ALT-A", "ALT-B", "ALT-X", "OPT-1"]
    assert sorted(r for r in ranks(result).values() if r is not None) == [1, 2, 3]
