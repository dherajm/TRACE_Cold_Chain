"""Insulin what-if: daily demand 420 → 500, Recovery Planner part (spec §11.1; AC-38).

The baseline and per-option Clock values are checked in test_insulin_clock.py.
Here: OPT-A no longer prevents the stock-out, and the ranking stays B, A, C.
"""

from tests.regression.test_insulin_planner import insulin_plan, results


def test_ac38_demand_500_evaluations_and_ranks() -> None:
    assert results(insulin_plan(daily_demand=500)) == {
        "OPT-B": (True, False, 10, None, 0, 1),
        "OPT-A": (False, False, 7, 11, 40, 2),
        "OPT-C": (False, False, 7, 9, 880, 3),
    }


def test_ac38_opt_a_prevents_stockout_changes_to_false() -> None:
    def prevents(demand: int) -> bool | None:
        plan = insulin_plan(daily_demand=demand)
        return next(c.evaluation.prevents_stockout for c in plan.candidates if c.evaluation.candidate_id == "OPT-A")

    assert (prevents(420), prevents(500)) == (True, False)
