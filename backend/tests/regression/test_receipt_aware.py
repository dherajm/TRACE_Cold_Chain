"""Receipt-aware reference cases EC-CLK-13 to EC-CLK-16 (CLAUDE.md §9.2; spec §14.1; AC-17)."""

from typing import Any

from app.engines.stockout.clock import _ClockResult, _run_kernel

INSULIN = {"opening_inventory": 4200, "daily_demand": 420, "safety_stock": 840, "arrival_day": 12, "receipts": []}


def clock(**overrides: Any) -> _ClockResult:
    result = _run_kernel(**{**INSULIN, **overrides})
    assert isinstance(result, _ClockResult), result
    return result


def test_ec_clk_13_receipt_before_the_shortfall() -> None:
    result = clock(receipts=[(10, 420)])
    assert [row.end_of_day_inventory for row in result.projection[7:]] == [840, 420, 420, 0]  # Days 8-11
    assert result.breach_day == 9
    assert result.stockout_day is None
    assert result.uncovered_days == 0
    assert result.total_unmet_demand == 0
    assert result.last_fully_covered_day == 11
    assert result.min_end_of_day_inventory == 0
    assert result.days_of_cover == 10
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (0, None)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (840, 9)
    assert result.safety_deficits[10] == 4620 + 840 - 4200 - 420 == 840  # K(11)


def test_ec_clk_14_receipt_after_the_shortfall_cannot_hide_it() -> None:
    result = clock(arrival_day=15, receipts=[(12, 2000)])
    baseline = clock()
    assert result.projection[:10] == baseline.projection[:10]  # Days 1-10 match §11.1
    day_11 = result.projection[10]
    assert (day_11.end_of_day_inventory, day_11.unmet_demand) == (0, 420)
    assert [row.end_of_day_inventory for row in result.projection[11:]] == [1580, 1160, 740]  # Days 12-14
    assert result.breach_day == 9
    assert result.stockout_day == 11
    assert result.uncovered_days == 1
    assert result.total_unmet_demand == 420
    assert result.last_fully_covered_day == 10
    assert result.min_end_of_day_inventory == 0
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (420, 11)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (1260, 9)
    # An end-of-horizon formula using total receipts would wrongly give 0 and 520.
    assert (result.stockout_deficits[-1], result.safety_deficits[-1]) == (-320, 520)


def test_ec_clk_15_receipt_on_the_arrival_day_is_ignored() -> None:
    result = clock(receipts=[(12, 420)])
    baseline = clock()
    assert result.ignored_receipts == ((12, 420),)
    assert result.projection == baseline.projection
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (420, 11)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (1260, 9)
    assert result.breach_day == 9
    assert result.stockout_day == 11
    assert result.total_unmet_demand == 420


def test_ec_clk_16_empty_horizon_ignores_a_day_1_receipt() -> None:
    result = clock(arrival_day=1, opening_inventory=800, receipts=[(1, 500)])
    assert result.horizon_empty is True
    assert result.projection == ()
    assert result.ignored_receipts == ((1, 500),)
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (0, None)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (0, None)
    assert result.days_of_cover == 1
    assert result.min_end_of_day_inventory is None
    assert result.uncovered_days == 0
    assert result.total_unmet_demand == 0
