"""Recovery Planner candidates and evaluation (FR-REC-01 to FR-REC-03, FR-REC-05; EC-REC-04, EC-REC-06)."""

import pytest

from app.models.common import Basis, CandidateKind, EstimateStatus
from app.recovery.inputs import FIELD_INVALID, PLANNER_DUPLICATE_CANDIDATE_ID, PlannerContractViolation
from app.recovery.planner import _plan_candidates
from tests.unit.recovery.builders import by_id, estimate, option, plan, request


def test_candidates_come_only_from_estimates_and_supply_options() -> None:
    result = plan(estimates=(estimate("ALT-1", 5),), options=(option("OPT-1", 100, 3),))
    candidates = by_id(result)
    assert set(candidates) == {"ALT-1", "OPT-1"}
    alt, opt = candidates["ALT-1"].evaluation, candidates["OPT-1"].evaluation
    assert (alt.candidate_kind, alt.profile_id, alt.option_id) == (CandidateKind.TRANSPORT_ALTERNATIVE, "ALT-1", None)
    assert (opt.candidate_kind, opt.profile_id, opt.option_id) == (CandidateKind.SUPPLY_OPTION, None, "OPT-1")


def test_duplicate_candidate_id_is_a_contract_violation() -> None:
    with pytest.raises(PlannerContractViolation) as raised:
        plan(estimates=(estimate("X", 5),), options=(option("X", 100, 3),))
    assert raised.value.code == PLANNER_DUPLICATE_CANDIDATE_ID


def test_transport_alternative_uses_its_own_arrival_as_a() -> None:
    evaluation = by_id(plan(estimates=(estimate("ALT-1", 13),)))["ALT-1"].evaluation
    impact = evaluation.inventory_impact
    assert impact is not None and impact.horizon_last_day == 12
    # 1,000 opening at 100/day: Days 11-12 unmet, breach when end-of-day falls below 200 (Day 9).
    assert (evaluation.resulting_stockout_day, evaluation.resulting_breach_day) == (11, 9)
    assert evaluation.resulting_total_unmet_demand == 200
    assert (evaluation.prevents_stockout, evaluation.maintains_safety_stock) == (False, False)
    assert evaluation.arrival_day == 13


def test_supply_option_is_a_receipt_against_the_current_plans_arrival() -> None:
    evaluation = by_id(plan(options=(option("OPT-1", 300, 9),), baseline_arrival_day=13))["OPT-1"].evaluation
    impact = evaluation.inventory_impact
    assert impact is not None and impact.horizon_last_day == 12
    assert [row.receipts for row in impact.projection if row.receipts] == [300]
    assert evaluation.resulting_total_unmet_demand == 0
    assert evaluation.prevents_stockout is True and evaluation.arrival_day == 9


def test_scheduled_receipts_apply_to_every_candidate() -> None:
    result = plan(
        estimates=(estimate("ALT-1", 13),),
        options=(option("OPT-1", 100, 5),),
        baseline_arrival_day=13,
        scheduled_receipts=((10, 200),),
    )
    for candidate in result.candidates:
        assert candidate.evaluation.inventory_impact is not None
        assert candidate.evaluation.inventory_impact.projection[9].receipts == 200  # Day 10


def test_ec_rec_04_option_arriving_on_or_after_the_current_arrival_does_not_help() -> None:
    result = plan(options=(option("OPT-ON", 5000, 13), option("OPT-AFTER", 5000, 20)), baseline_arrival_day=13)
    for option_id in ("OPT-ON", "OPT-AFTER"):
        evaluation = by_id(result)[option_id].evaluation
        assert evaluation.evaluable is True and evaluation.prevents_stockout is False
        assert evaluation.inventory_impact is not None and evaluation.inventory_impact.ignored_receipts
        assert by_id(result)[option_id].rank is not None


def test_ec_rec_06_unknown_current_arrival_makes_options_not_evaluable_but_alternatives_ranked() -> None:
    result = plan(
        estimates=(estimate("ALT-1", 5), estimate("ALT-CUR", None, status=EstimateStatus.TRANSIT_UNKNOWN, is_current_plan=True)),
        options=(option("OPT-1", 100, 3),),
        baseline_arrival_day=None,
    )
    candidates = by_id(result)
    opt = candidates["OPT-1"]
    assert (opt.evaluation.evaluable, opt.rank, opt.evaluation.inventory_impact) == (False, None, None)
    assert "current plan's arrival is unknown" in (opt.evaluation.not_ranked_reason or "")
    assert "closure of unknown duration" in (opt.evaluation.not_ranked_reason or "")
    assert candidates["ALT-1"].rank == 1
    assert candidates["ALT-CUR"].rank is None


@pytest.mark.parametrize("status", [EstimateStatus.TRANSIT_UNKNOWN, EstimateStatus.EXCLUDED])
def test_alternatives_without_a_known_arrival_are_listed_not_ranked(status: EstimateStatus) -> None:
    result = plan(estimates=(estimate("ALT-1", 5), estimate("ALT-2", None, status=status)))
    unranked = by_id(result)["ALT-2"]
    assert (unranked.rank, unranked.ranking_keys, unranked.evaluation.evaluable) == (None, None, False)
    assert unranked.evaluation.prevents_stockout is None
    assert str(status) in (unranked.evaluation.not_ranked_reason or "")


def test_transit_unknown_alternative_keeps_its_known_cost() -> None:
    evaluation = by_id(plan(estimates=(estimate("ALT-1", None, status=EstimateStatus.TRANSIT_UNKNOWN, cost=450),)))["ALT-1"].evaluation
    assert (evaluation.cost, evaluation.cost_currency, evaluation.cost_basis) == (450, "EUR", Basis.DERIVED)


def test_cost_unknown_alternative_is_still_ranked() -> None:
    candidate = by_id(plan(estimates=(estimate("ALT-1", 5, status=EstimateStatus.COST_UNKNOWN, cost=None),)))["ALT-1"]
    assert candidate.rank == 1
    assert (candidate.evaluation.cost, candidate.evaluation.cost_basis) == (None, Basis.UNKNOWN)


def test_supply_option_cost_and_basis() -> None:
    known = by_id(plan(options=(option("OPT-1", 100, 3, cost=(500, "EUR")),)))["OPT-1"].evaluation
    unknown = by_id(plan(options=(option("OPT-1", 100, 3),)))["OPT-1"].evaluation
    assert (known.cost, known.cost_currency, known.cost_basis) == (500, "EUR", Basis.USER_PROVIDED)
    assert (unknown.cost, unknown.cost_currency, unknown.cost_basis) == (None, None, Basis.UNKNOWN)


def test_invalid_supply_option_quantity_fails_closed() -> None:
    with pytest.raises(PlannerContractViolation) as raised:
        plan(options=(option("OPT-1", -5, 3),))
    assert raised.value.code == FIELD_INVALID and "OPT-1" in str(raised.value)


@pytest.mark.parametrize(
    ("arrival", "reason"),
    [(None, None), (None, "  "), (0, None), (True, None), (12, "stray reason")],
)
def test_current_plan_arrival_must_be_a_day_or_unknown_with_a_reason(arrival: object, reason: object) -> None:
    with pytest.raises(PlannerContractViolation) as raised:
        _plan_candidates(request(options=(option("OPT-1", 10, 3),), baseline_arrival_day=arrival, baseline_arrival_unknown_reason=reason))
    assert raised.value.code == FIELD_INVALID


@pytest.mark.parametrize(
    "fields",
    [
        # Checked even when the current arrival is unknown and no option is evaluated.
        {"options": (option("OPT-1", -5, 3),), "baseline_arrival_day": None},
        {"options": (option("OPT-1", 5, 0),), "baseline_arrival_day": None},
        {"options": (option("OPT-1", 5, 3, cost=(-100, "EUR")),)},
        {"options": (option("OPT-1", 5, 3, cost=(100, "euro")),)},
        {"options": (option("OPT-1", 5, 3, cost=(True, "EUR")),)},
        # Checked even when no candidate is evaluated.
        {"opening_inventory": -1},
        {"daily_demand": 1.5},
        {"estimates": (estimate("ALT-1", None, status=EstimateStatus.TRANSIT_UNKNOWN),), "scheduled_receipts": ((2, -1),)},
        {"scheduled_receipts": ((0, 10),)},
    ],
)
def test_invalid_inputs_fail_closed_whether_or_not_they_are_evaluated(fields: dict[str, object]) -> None:
    with pytest.raises(PlannerContractViolation) as raised:
        plan(**fields)
    assert raised.value.code == FIELD_INVALID


def test_empty_horizon_when_the_current_plan_arrives_on_day_1() -> None:
    candidate = by_id(plan(options=(option("OPT-1", 10, 1),), baseline_arrival_day=1))["OPT-1"]
    assert candidate.rank == 1
    assert (candidate.evaluation.prevents_stockout, candidate.evaluation.resulting_total_unmet_demand) == (True, 0)


def test_kernel_is_deterministic() -> None:
    req = request(estimates=(estimate("ALT-1", 5), estimate("ALT-2", 9)), options=(option("OPT-1", 100, 3),))
    assert _plan_candidates(req) == _plan_candidates(req)
