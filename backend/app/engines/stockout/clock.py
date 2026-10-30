"""Stock-out Clock numerical kernel (spec §8, §8.1, §8.2; CLAUDE.md §3; FR-CLK-01 to FR-CLK-09).

Pure: no I/O, clock reads, or randomness. Integers only.

Only the numerical kernel is implemented. The contract-facing
`project_inventory(ClockRequest, TraceBuilder) -> InventoryImpact` is not:
its TracedValue outputs need a `source` assignment for TRACE-computed values
(C-10) and Clock rule IDs for their trace entries (C-08). Until then the
kernel's result is a private structure that must not be serialized,
persisted, or passed across a component boundary (Technical Design §5.3).

A `None` day in the result means the event does not occur in the horizon,
or the horizon is empty (`horizon_empty`); `days_of_cover` is `None` only
when daily demand is 0 (unbounded).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.models.errors import ContractError

FIELD_INVALID = "FIELD_INVALID"


@dataclass(frozen=True)
class _DayProjection:
    day: int
    receipts: int
    demand: int
    demand_met: int
    unmet_demand: int
    end_of_day_inventory: int


@dataclass(frozen=True)
class _ClockResult:
    horizon_last_day: int | None  # A − 1; None when the horizon is empty
    horizon_empty: bool
    projection: tuple[_DayProjection, ...]
    stockout_deficits: tuple[int, ...]  # S(d) for each horizon day
    safety_deficits: tuple[int, ...]  # K(d) for each horizon day
    days_of_cover: int | None
    breach_day: int | None
    stockout_day: int | None
    last_fully_covered_day: int | None
    uncovered_days: int
    total_unmet_demand: int
    min_end_of_day_inventory: int | None
    extra_to_avoid_stockout: int
    extra_to_avoid_stockout_needed_by: int | None
    extra_to_maintain_safety_stock: int
    extra_to_maintain_safety_stock_needed_by: int | None
    prevents_stockout: bool
    maintains_safety_stock: bool
    ignored_receipts: tuple[tuple[int, int], ...]  # receipts on or after Day A


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_non_negative(field: str, value: object) -> ContractError | None:
    if not _is_int(value) or value < 0:  # type: ignore[operator]
        return ContractError(code=FIELD_INVALID, field=field, message=f"{field} must be a non-negative integer")
    return None


def _validate(
    opening_inventory: object,
    daily_demand: object,
    safety_stock: object,
    receipts: object,
) -> list[ContractError]:
    """FR-CLK-02: negative or non-integer quantities and receipts on Day < 1 are rejected."""
    errors = [
        error
        for field, value in (
            ("opening_inventory", opening_inventory),
            ("daily_demand", daily_demand),
            ("safety_stock", safety_stock),
        )
        if (error := _check_non_negative(field, value)) is not None
    ]
    if not isinstance(receipts, (list, tuple)):
        errors.append(ContractError(code=FIELD_INVALID, field="receipts", message="receipts must be a list of (day, quantity) pairs"))
        return errors
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, (list, tuple)) or len(receipt) != 2:
            errors.append(
                ContractError(code=FIELD_INVALID, field=f"receipts.{index}", message="a receipt must be a (day, quantity) pair")
            )
            continue
        day, quantity = receipt
        if not _is_int(day) or day < 1:
            errors.append(
                ContractError(code=FIELD_INVALID, field=f"receipts.{index}.day", message="a receipt day must be an integer of at least 1")
            )
        # Zero quantities are accepted (P-24; Technical Design default).
        if (error := _check_non_negative(f"receipts.{index}.quantity", quantity)) is not None:
            errors.append(error)
    return errors


def _days_of_cover(opening: int, demand: int) -> int | None:
    """floor(opening / demand) from on-hand inventory only; None (unbounded) when demand is 0."""
    return None if demand == 0 else opening // demand


def _daily_projection(
    opening: int, demand: int, arrival_day: int, receipts_by_day: dict[int, int]
) -> tuple[_DayProjection, ...]:
    """Days 1 to A − 1: start-of-day receipts, then demand; unmet demand is not carried forward."""
    rows = []
    inventory = opening
    for day in range(1, arrival_day):
        received = receipts_by_day.get(day, 0)
        start_of_day = inventory + received
        met = min(start_of_day, demand)
        inventory = start_of_day - met
        rows.append(_DayProjection(day, received, demand, met, demand - met, inventory))
    return tuple(rows)


def _breach_and_stockout(projection: tuple[_DayProjection, ...], safety_stock: int) -> tuple[int | None, int | None]:
    breach = next((row.day for row in projection if row.end_of_day_inventory < safety_stock), None)
    stockout = next((row.day for row in projection if row.unmet_demand > 0), None)
    return breach, stockout


def _last_fully_covered_day(horizon_last_day: int | None, stockout_day: int | None) -> int | None:
    if horizon_last_day is None:
        return None
    if stockout_day is None:
        return horizon_last_day
    return None if stockout_day == 1 else stockout_day - 1


def _deficits(
    opening: int, demand: int, safety_stock: int, arrival_day: int, receipts_by_day: dict[int, int]
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """S(d) = demand × d − opening − R(d); K(d) = S(d) + safety_stock (spec §8.2)."""
    stockout, safety = [], []
    cumulative_receipts = 0
    for day in range(1, arrival_day):
        cumulative_receipts += receipts_by_day.get(day, 0)
        s = demand * day - opening - cumulative_receipts
        stockout.append(s)
        safety.append(s + safety_stock)
    return tuple(stockout), tuple(safety)


def _required_quantity(deficits: tuple[int, ...]) -> tuple[int, int | None]:
    """A single delivery: max(0, max deficit), needed by the start of the first day with a positive deficit."""
    quantity = max(0, max(deficits, default=0))
    needed_by = next((day for day, deficit in enumerate(deficits, start=1) if deficit > 0), None)
    return quantity, needed_by


def _run_kernel(
    *,
    opening_inventory: int,
    daily_demand: int,
    safety_stock: int,
    arrival_day: int,
    receipts: Sequence[tuple[int, int]],
) -> _ClockResult | list[ContractError]:
    """Project inventory and compute every Stock-out Clock metric.

    Returns ContractErrors for invalid quantities or receipts (FR-CLK-02).
    An arrival day that is not an integer ≥ 1 is a contract violation: callers
    never pass an unknown or guessed A (contracts §5.2, §5.6).
    """
    if not _is_int(arrival_day) or arrival_day < 1:
        raise ValueError("arrival_day must be a known integer of at least 1; callers handle unknown arrival days")
    errors = _validate(opening_inventory, daily_demand, safety_stock, receipts)
    if errors:
        return errors

    receipts_by_day: dict[int, int] = {}
    ignored = []
    for day, quantity in receipts:
        if day >= arrival_day:
            ignored.append((day, quantity))
        else:
            receipts_by_day[day] = receipts_by_day.get(day, 0) + quantity

    horizon_empty = arrival_day == 1
    horizon_last_day = None if horizon_empty else arrival_day - 1
    projection = _daily_projection(opening_inventory, daily_demand, arrival_day, receipts_by_day)
    breach_day, stockout_day = _breach_and_stockout(projection, safety_stock)
    stockout_deficits, safety_deficits = _deficits(
        opening_inventory, daily_demand, safety_stock, arrival_day, receipts_by_day
    )
    avoid_quantity, avoid_needed_by = _required_quantity(stockout_deficits)
    maintain_quantity, maintain_needed_by = _required_quantity(safety_deficits)

    return _ClockResult(
        horizon_last_day=horizon_last_day,
        horizon_empty=horizon_empty,
        projection=projection,
        stockout_deficits=stockout_deficits,
        safety_deficits=safety_deficits,
        days_of_cover=_days_of_cover(opening_inventory, daily_demand),
        breach_day=breach_day,
        stockout_day=stockout_day,
        last_fully_covered_day=_last_fully_covered_day(horizon_last_day, stockout_day),
        uncovered_days=sum(1 for row in projection if row.unmet_demand > 0),
        total_unmet_demand=sum(row.unmet_demand for row in projection),
        min_end_of_day_inventory=min((row.end_of_day_inventory for row in projection), default=None),
        extra_to_avoid_stockout=avoid_quantity,
        extra_to_avoid_stockout_needed_by=avoid_needed_by,
        extra_to_maintain_safety_stock=maintain_quantity,
        extra_to_maintain_safety_stock_needed_by=maintain_needed_by,
        # S(d) ≤ 0 / K(d) ≤ 0 on every horizon day; true for an empty horizon (contracts §5.4).
        prevents_stockout=all(s <= 0 for s in stockout_deficits),
        maintains_safety_stock=all(k <= 0 for k in safety_deficits),
        ignored_receipts=tuple(ignored),
    )
