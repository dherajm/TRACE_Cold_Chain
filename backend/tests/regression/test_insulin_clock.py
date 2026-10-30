"""Insulin regression fixture through the Stock-out Clock (CLAUDE.md §9.1; spec §11.1; AC-01).

Only Clock outputs are checked. Supply options are evaluated here as scheduled
receipts; their ranking, compliance, and recommendation belong to the Recovery
Planner and Compliance Engine (M4, M5).
"""

from typing import Any

import pytest

from app.engines.stockout.clock import _ClockResult, _run_kernel

INSULIN = {"opening_inventory": 4200, "daily_demand": 420, "safety_stock": 840, "arrival_day": 12, "receipts": []}


def clock(**overrides: Any) -> _ClockResult:
    result = _run_kernel(**{**INSULIN, **overrides})
    assert isinstance(result, _ClockResult), result
    return result


def test_baseline_projection_matches_golden_table() -> None:
    result = clock()
    assert result.horizon_last_day == 11
    assert result.horizon_empty is False
    assert [row.day for row in result.projection] == list(range(1, 12))
    assert [row.end_of_day_inventory for row in result.projection] == [
        3780, 3360, 2940, 2520, 2100, 1680, 1260, 840, 420, 0, 0,
    ]
    assert [row.unmet_demand for row in result.projection] == [0] * 10 + [420]


def test_baseline_golden_metrics() -> None:
    result = clock()
    assert result.days_of_cover == 10
    assert result.breach_day == 9
    assert result.stockout_day == 11
    assert result.last_fully_covered_day == 10
    assert result.uncovered_days == 1
    assert result.total_unmet_demand == 420
    assert result.min_end_of_day_inventory == 0
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (420, 11)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (1260, 9)
    assert result.prevents_stockout is False
    assert result.maintains_safety_stock is False


@pytest.mark.parametrize(
    ("label", "receipt", "prevents", "maintains", "breach_day", "unmet"),
    [
        ("OPT-B alternate supplier", (7, 1500), True, True, None, 0),
        ("OPT-A stock transfer", (8, 1260), True, True, None, 0),
        ("OPT-C expedite", (11, 420), True, False, 9, 0),
    ],
)
def test_supply_options_as_receipts(
    label: str, receipt: tuple[int, int], prevents: bool, maintains: bool, breach_day: int | None, unmet: int
) -> None:
    result = clock(receipts=[receipt])
    assert result.prevents_stockout is prevents, label
    assert result.maintains_safety_stock is maintains, label
    assert result.breach_day == breach_day, label
    assert result.total_unmet_demand == unmet, label


def test_opt_a_check_values() -> None:
    result = clock(receipts=[(8, 1260)])
    assert [row.end_of_day_inventory for row in result.projection[6:]] == [1260, 2100, 1680, 1260, 840]
    assert result.min_end_of_day_inventory == 840


def test_opt_c_check_values() -> None:
    result = clock(receipts=[(11, 420)])
    assert result.projection[9].end_of_day_inventory == 0  # Day 10
    day_11 = result.projection[10]
    assert (day_11.receipts, day_11.end_of_day_inventory, day_11.unmet_demand) == (420, 0, 0)


def test_demand_500_what_if_baseline() -> None:
    result = clock(daily_demand=500)
    assert result.breach_day == 7
    assert result.stockout_day == 9
    assert result.total_unmet_demand == 1300
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (1300, 9)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (2140, 7)


@pytest.mark.parametrize(
    ("label", "receipt", "prevents", "maintains", "stockout_day", "breach_day", "unmet"),
    [
        ("OPT-A stock transfer", (8, 1260), False, False, 11, 7, 40),
        ("OPT-B alternate supplier", (7, 1500), True, False, None, 10, 0),
        ("OPT-C expedite", (11, 420), False, False, 9, 7, 880),
    ],
)
def test_demand_500_what_if_options(
    label: str,
    receipt: tuple[int, int],
    prevents: bool,
    maintains: bool,
    stockout_day: int | None,
    breach_day: int,
    unmet: int,
) -> None:
    result = clock(daily_demand=500, receipts=[receipt])
    assert result.prevents_stockout is prevents, label
    assert result.maintains_safety_stock is maintains, label
    assert result.stockout_day == stockout_day, label
    assert result.breach_day == breach_day, label
    assert result.total_unmet_demand == unmet, label
