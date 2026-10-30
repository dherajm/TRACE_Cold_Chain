"""TF-1 baseline variant V1: Stock-out Clock part only (CLAUDE.md §9.3; spec §11.2).

The current plan's arrival day (A = 38) is the TTCE result for ALT-SUEZ. It is
given directly here; TTCE, ranking, and compliance checks are added with M3-M5.
"""

from app.engines.stockout.clock import _ClockResult, _run_kernel


def test_baseline_impact_for_current_plan() -> None:
    result = _run_kernel(opening_inventory=6000, daily_demand=500, safety_stock=1000, arrival_day=38, receipts=[])
    assert isinstance(result, _ClockResult)
    assert result.days_of_cover == 12
    assert result.breach_day == 11
    assert result.stockout_day == 13
    assert result.total_unmet_demand == 12500
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (12500, 13)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (13500, 11)
