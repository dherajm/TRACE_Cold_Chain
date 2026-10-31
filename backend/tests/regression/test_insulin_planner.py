"""Insulin regression fixture through the Recovery Planner (CLAUDE.md §9.1; spec §11.1; AC-02, AC-38).

The fixture has no route plan, so the only candidates are the three supply
options, evaluated against the direct arrival Day 12. The fixture gives no
option costs, so cost is unknown for all three and key 5 never decides.
Compliance and the recommendation (OPT-A) belong to M5 and the orchestrator.
"""

import pytest

from app.models.common import Basis, OptionType
from app.recovery.inputs import UNKNOWN, _PlannerRequest, _SupplyOption
from app.recovery.planner import _plan_candidates, _PlannerResult

OPTIONS = (
    _SupplyOption("OPT-A", OptionType.STOCK_TRANSFER, 1260, 8, UNKNOWN, Basis.SIMULATED),
    _SupplyOption("OPT-B", OptionType.ALTERNATE_SUPPLIER, 1500, 7, UNKNOWN, Basis.SIMULATED),
    _SupplyOption("OPT-C", OptionType.EXPEDITE, 420, 11, UNKNOWN, Basis.SIMULATED),
)


def insulin_plan(daily_demand: int = 420) -> _PlannerResult:
    return _plan_candidates(
        _PlannerRequest(
            baseline_arrival_day=12,
            baseline_arrival_unknown_reason=None,
            opening_inventory=4200,
            daily_demand=daily_demand,
            safety_stock=840,
            scheduled_receipts=(),
            transport_estimates=(),
            supply_options=OPTIONS,
        )
    )


def results(plan: _PlannerResult) -> dict[str, tuple[object, ...]]:
    return {
        c.evaluation.candidate_id: (
            c.evaluation.prevents_stockout,
            c.evaluation.maintains_safety_stock,
            c.evaluation.resulting_breach_day,
            c.evaluation.resulting_stockout_day,
            c.evaluation.resulting_total_unmet_demand,
            c.rank,
        )
        for c in plan.candidates
    }


def test_ac02_evaluations_and_ranks() -> None:
    plan = insulin_plan()
    assert plan.status == "candidates_present"
    assert results(plan) == {
        "OPT-B": (True, True, None, None, 0, 1),
        "OPT-A": (True, True, None, None, 0, 2),
        "OPT-C": (True, False, 9, None, 0, 3),
    }


def test_ac02_b_outranks_a_on_arrival_day_after_tying_on_keys_1_to_3() -> None:
    plan = insulin_plan()
    keys = {c.evaluation.candidate_id: c.ranking_keys for c in plan.candidates}
    a, b = keys["OPT-A"], keys["OPT-B"]
    assert a is not None and b is not None
    assert (a.k1_prevents_stockout, a.k2_maintains_safety_stock, a.k3_total_unmet) == (
        b.k1_prevents_stockout, b.k2_maintains_safety_stock, b.k3_total_unmet,
    )
    assert (b.k4_arrival_day, a.k4_arrival_day) == (7, 8)
    assert all(k is not None and k.k5_cost is None for k in keys.values())


@pytest.mark.parametrize("candidate", ["OPT-A", "OPT-B", "OPT-C"])
def test_options_carry_their_arrival_day_and_unknown_cost(candidate: str) -> None:
    evaluation = next(c.evaluation for c in insulin_plan().candidates if c.evaluation.candidate_id == candidate)
    assert evaluation.arrival_day == {"OPT-A": 8, "OPT-B": 7, "OPT-C": 11}[candidate]
    assert (evaluation.cost, evaluation.cost_basis) == (None, Basis.UNKNOWN)
