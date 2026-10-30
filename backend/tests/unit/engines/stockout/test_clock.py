"""Stock-out Clock kernel: spec §14.1 EC-CLK-01 to EC-CLK-12, P-24, validation, and invariants.

EC-CLK-13 to EC-CLK-16 and the fixture golden values are in tests/regression/.
These tests use the module-private kernel on purpose: the contract-facing
InventoryImpact is blocked by C-10 and C-08.
"""

from typing import Any

import pytest

from app.engines.stockout.clock import _ClockResult, _run_kernel
from app.models.errors import ContractError

BASE = {"opening_inventory": 4200, "daily_demand": 420, "safety_stock": 840, "arrival_day": 12, "receipts": []}


def clock(**overrides: Any) -> _ClockResult:
    result = _run_kernel(**{**BASE, **overrides})
    assert isinstance(result, _ClockResult), result
    return result


def errors(**overrides: Any) -> list[ContractError]:
    result = _run_kernel(**{**BASE, **overrides})
    assert isinstance(result, list), result
    return result


def end_of_day(result: _ClockResult) -> list[int]:
    return [row.end_of_day_inventory for row in result.projection]


def unmet(result: _ClockResult) -> list[int]:
    return [row.unmet_demand for row in result.projection]


# --- EC-CLK-01 to EC-CLK-12 ---------------------------------------------------


def test_ec_clk_01_end_of_day_equal_to_safety_stock_is_not_a_breach() -> None:
    result = clock()
    assert result.projection[7].day == 8
    assert result.projection[7].end_of_day_inventory == 840
    assert result.breach_day == 9


def test_ec_clk_02_demand_does_not_divide_inventory_evenly() -> None:
    result = clock(opening_inventory=4000)
    assert result.days_of_cover == 9
    assert result.projection[8].end_of_day_inventory == 220  # Day 9
    day_10 = result.projection[9]
    assert (day_10.demand_met, day_10.unmet_demand) == (220, 200)
    assert result.stockout_day == 10
    assert result.projection[10].unmet_demand == 420  # Day 11
    assert result.total_unmet_demand == 620 == 420 * 11 - 4000


def test_ec_clk_03_zero_demand_with_opening_at_or_above_safety_stock() -> None:
    result = clock(daily_demand=0)
    assert result.days_of_cover is None  # unbounded
    assert result.stockout_day is None
    assert result.breach_day is None
    assert result.total_unmet_demand == 0


def test_ec_clk_03_zero_demand_with_opening_below_safety_stock_breaches_on_day_1() -> None:
    result = clock(daily_demand=0, opening_inventory=800)
    assert result.days_of_cover is None
    assert result.stockout_day is None
    assert result.breach_day == 1


@pytest.mark.parametrize(("safety_stock", "breach_day"), [(840, 1), (0, None)])
def test_ec_clk_04_zero_opening_inventory(safety_stock: int, breach_day: int | None) -> None:
    result = clock(opening_inventory=0, safety_stock=safety_stock)
    assert result.stockout_day == 1
    assert result.breach_day == breach_day
    assert result.last_fully_covered_day is None  # does not occur: stock-out on Day 1
    assert result.days_of_cover == 0


def test_ec_clk_05_opening_below_safety_stock_breaches_on_day_1() -> None:
    assert clock(opening_inventory=800).breach_day == 1


def test_ec_clk_06_zero_safety_stock() -> None:
    result = clock(safety_stock=0)
    assert result.breach_day is None
    assert result.stockout_day == 11
    assert result.extra_to_maintain_safety_stock == result.extra_to_avoid_stockout == 420
    assert result.extra_to_maintain_safety_stock_needed_by == result.stockout_day


def _assert_empty_horizon(result: _ClockResult) -> None:
    assert result.horizon_empty is True
    assert result.horizon_last_day is None
    assert result.projection == ()
    assert result.breach_day is None
    assert result.stockout_day is None
    assert result.last_fully_covered_day is None
    assert result.min_end_of_day_inventory is None
    assert result.extra_to_avoid_stockout_needed_by is None
    assert result.extra_to_maintain_safety_stock_needed_by is None
    assert result.uncovered_days == 0
    assert result.total_unmet_demand == 0
    assert result.extra_to_avoid_stockout == 0
    assert result.extra_to_maintain_safety_stock == 0
    assert result.prevents_stockout is True
    assert result.maintains_safety_stock is True


def test_ec_clk_07_arrival_day_1_with_fixture_values() -> None:
    result = clock(arrival_day=1)
    _assert_empty_horizon(result)
    assert result.days_of_cover == 10


def test_ec_clk_07a_arrival_day_1_with_opening_below_safety_stock() -> None:
    result = clock(arrival_day=1, opening_inventory=800)
    _assert_empty_horizon(result)  # both quantities 0, not 40
    assert result.days_of_cover == 1


def test_ec_clk_08_far_future_arrival_reports_unmet_per_day_without_carry_forward() -> None:
    result = clock(arrival_day=30)
    assert len(result.projection) == 29
    assert unmet(result) == [0] * 10 + [420] * 19
    assert end_of_day(result)[10:] == [0] * 19
    assert result.uncovered_days == 19
    assert result.total_unmet_demand == 420 * 19
    assert result.stockout_day == 11
    assert result.last_fully_covered_day == 10


@pytest.mark.parametrize("field", ["opening_inventory", "daily_demand", "safety_stock"])
@pytest.mark.parametrize("value", [-1, 4.0, 4.5, "420", True, None], ids=repr)
def test_ec_clk_09_invalid_or_missing_quantity_is_rejected(field: str, value: Any) -> None:
    found = errors(**{field: value})
    assert [(e.code, e.field) for e in found] == [("FIELD_INVALID", field)]


@pytest.mark.parametrize(
    ("receipts", "field"),
    [
        ([(0, 420)], "receipts.0.day"),
        ([(-1, 420)], "receipts.0.day"),
        ([(2.0, 420)], "receipts.0.day"),
        ([(None, 420)], "receipts.0.day"),
        ([(5, -1)], "receipts.0.quantity"),
        ([(5, 1.5)], "receipts.0.quantity"),
        ([(5, None)], "receipts.0.quantity"),
        ([(5, 420), (5,)], "receipts.1"),
        (None, "receipts"),
    ],
)
def test_ec_clk_09_invalid_receipt_is_rejected(receipts: Any, field: str) -> None:
    assert [(e.code, e.field) for e in errors(receipts=receipts)] == [("FIELD_INVALID", field)]


def test_ec_clk_09_every_invalid_field_is_reported() -> None:
    found = errors(opening_inventory=-1, safety_stock=1.5, receipts=[(0, -3)])
    assert [e.field for e in found] == ["opening_inventory", "safety_stock", "receipts.0.day", "receipts.0.quantity"]


@pytest.mark.parametrize("arrival_day", [0, -3, None, "unknown", 12.0, True])
def test_ec_clk_09_invalid_arrival_day_is_a_contract_violation(arrival_day: Any) -> None:
    with pytest.raises(ValueError, match="arrival_day"):
        _run_kernel(**{**BASE, "arrival_day": arrival_day})


def test_ec_clk_09_missing_argument_is_rejected() -> None:
    data = dict(BASE)
    del data["daily_demand"]
    with pytest.raises(TypeError):
        _run_kernel(**data)


def test_ec_clk_10_receipt_on_the_stockout_day_is_applied_before_demand() -> None:
    result = clock(receipts=[(11, 420)])
    day_11 = result.projection[10]
    assert (day_11.receipts, day_11.demand_met, day_11.unmet_demand, day_11.end_of_day_inventory) == (420, 420, 0, 0)
    assert result.stockout_day is None
    assert result.total_unmet_demand == 0


def test_ec_clk_11_multiple_receipts_on_the_same_day_are_summed() -> None:
    split = clock(receipts=[(10, 200), (10, 220)])
    single = clock(receipts=[(10, 420)])
    assert split.projection[9].receipts == 420
    assert split.projection == single.projection
    assert split.extra_to_maintain_safety_stock == single.extra_to_maintain_safety_stock


@pytest.mark.parametrize("scale", [10**9, 10**18])
def test_ec_clk_12_very_large_values_stay_exact(scale: int) -> None:
    opening, demand, safety = 10 * scale + 7, scale, 2 * scale
    result = clock(opening_inventory=opening, daily_demand=demand, safety_stock=safety, receipts=[(3, scale + 1)])
    assert result.days_of_cover == 10
    # Day 11 ends at opening + receipt − 11 × demand = 8, so no stock-out occurs before arrival.
    assert result.projection[10].end_of_day_inventory == opening + scale + 1 - 11 * demand == 8
    assert result.stockout_day is None
    assert result.extra_to_avoid_stockout == 0
    assert result.breach_day == 10  # Day 10 ends at scale + 8, below 2 × scale
    assert result.extra_to_maintain_safety_stock == demand * 11 + safety - opening - (scale + 1) == 2 * scale - 8
    assert result.extra_to_maintain_safety_stock_needed_by == 10
    assert all(isinstance(row.end_of_day_inventory, int) for row in result.projection)


# --- P-24: zero-quantity receipts (Technical Design default: accepted) --------


def test_p24_zero_quantity_receipt_is_accepted_and_changes_nothing() -> None:
    with_zero = clock(receipts=[(5, 0)])
    without = clock()
    assert with_zero.projection == without.projection
    assert with_zero.extra_to_avoid_stockout == without.extra_to_avoid_stockout
    assert with_zero.ignored_receipts == ()


# --- Receipts outside the horizon ----------------------------------------------


def test_receipts_on_or_after_arrival_are_listed_as_ignored() -> None:
    result = clock(receipts=[(12, 420), (3, 100), (40, 5)])
    assert result.ignored_receipts == ((12, 420), (40, 5))
    assert result.projection[2].receipts == 100


# --- Invariants (contracts §5.5) over a deterministic grid ---------------------

GRID = [
    {"opening_inventory": o, "daily_demand": d, "safety_stock": s, "arrival_day": a, "receipts": r}
    for o in (0, 300, 1000)
    for d in (0, 100, 250)
    for s in (0, 400)
    for a in (1, 2, 6, 9)
    for r in ([], [(1, 0)], [(3, 500)], [(2, 100), (2, 50), (7, 900)])
]


@pytest.mark.parametrize("inputs", GRID)
def test_invariants_hold(inputs: dict[str, Any]) -> None:
    result = clock(**inputs)
    opening, demand, safety, arrival = (
        inputs["opening_inventory"], inputs["daily_demand"], inputs["safety_stock"], inputs["arrival_day"]
    )

    assert [row.day for row in result.projection] == list(range(1, arrival))
    assert all(row.end_of_day_inventory >= 0 for row in result.projection)
    assert all(row.demand_met + row.unmet_demand == demand for row in result.projection)

    # Start-of-day receipts, no carry-forward: each day starts from the previous end-of-day plus receipts.
    previous = opening
    for row in result.projection:
        start = previous + row.receipts
        assert row.demand_met == min(start, demand)
        previous = row.end_of_day_inventory

    # S(d) and K(d) exactly as spec §8.2.
    in_horizon = [(day, qty) for day, qty in inputs["receipts"] if day < arrival]
    for index, (s, k) in enumerate(zip(result.stockout_deficits, result.safety_deficits)):
        day = index + 1
        cumulative = sum(qty for rday, qty in in_horizon if rday <= day)
        assert s == demand * day - opening - cumulative
        assert k == s + safety

    # A required quantity is > 0 exactly when its needed-by day is non-null.
    assert (result.extra_to_avoid_stockout > 0) == (result.extra_to_avoid_stockout_needed_by is not None)
    assert (result.extra_to_maintain_safety_stock > 0) == (result.extra_to_maintain_safety_stock_needed_by is not None)

    # Spec §8.1: the needed-by days are the stock-out day and the earlier of breach and stock-out.
    assert result.extra_to_avoid_stockout_needed_by == result.stockout_day
    events = [day for day in (result.breach_day, result.stockout_day) if day is not None]
    assert result.extra_to_maintain_safety_stock_needed_by == (min(events) if events else None)

    # prevents / maintains agree with the required quantities.
    assert result.prevents_stockout == (result.extra_to_avoid_stockout == 0)
    assert result.maintains_safety_stock == (result.extra_to_maintain_safety_stock == 0)


@pytest.mark.parametrize("inputs", [g for g in GRID if g["arrival_day"] > 1])
def test_required_quantities_are_minimal_single_deliveries(inputs: dict[str, Any]) -> None:
    result = clock(**inputs)
    for quantity, needed_by, flag in (
        (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by, "prevents_stockout"),
        (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by, "maintains_safety_stock"),
    ):
        if quantity == 0:
            continue
        enough = clock(**{**inputs, "receipts": [*inputs["receipts"], (needed_by, quantity)]})
        short = clock(**{**inputs, "receipts": [*inputs["receipts"], (needed_by, quantity - 1)]})
        assert getattr(enough, flag) is True
        assert getattr(short, flag) is False


def test_kernel_is_deterministic() -> None:
    inputs = {**BASE, "receipts": [(10, 420), (3, 7)]}
    assert _run_kernel(**inputs) == _run_kernel(**inputs)


def test_result_is_frozen() -> None:
    result = clock()
    with pytest.raises(AttributeError):
        result.breach_day = 1  # type: ignore[misc]
