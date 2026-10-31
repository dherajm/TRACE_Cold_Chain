"""Contract boundary of the Stock-out Clock (AGENT_CONTRACTS.md §5.3, §5.4).

`run_clock_request` runs the unchanged kernel on a validated `ClockRequest`.
`clock_trace_drafts` (in `trace`) describes its outputs; once the caller has
built the run's trace from them, `inventory_impact` assembles the contract-facing
`InventoryImpact` whose values carry their entries' provenance.

`clock_input_sources` lists the sources of every data input the record reads,
including receipts read only to decide they fall on or after Day A (a
branch-deciding read, spec §7.1); the record-level `source` is propagated over
them. Each value's own source comes from its trace entry, which lists only the
inputs that value reads.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.engines.stockout.clock import _ClockResult, _run_kernel
from app.engines.stockout.rules import CLOCK_CONVENTIONS_VERSION
from app.engines.stockout.trace import horizon_json
from app.models.common import Basis, Source, json_pointer
from app.models.errors import ContractError
from app.models.inventory import (
    ClockRequest,
    DayProjection,
    ExtraUnits,
    Horizon,
    IgnoredReceipt,
    InventoryImpact,
    UnknownInventoryImpact,
)
from app.models.provenance import InputValue, NullMeaning, SupportingInput, TracedValue, propagate_source
from app.models.traces import TraceEntry, traced_from_entry


def run_clock_request(request: ClockRequest) -> _ClockResult | list[ContractError]:
    return _run_kernel(
        opening_inventory=request.opening_inventory.value,
        daily_demand=request.daily_demand.value,
        safety_stock=request.safety_stock.value,
        arrival_day=request.arrival_day.value,
        receipts=[(receipt.day.value, receipt.quantity.value) for receipt in request.receipts],
    )


def _input_values(request: ClockRequest) -> list["InputValue[Any]"]:
    values: list[InputValue[Any]] = [request.opening_inventory, request.daily_demand, request.safety_stock,
                                     request.arrival_day]
    for receipt in request.receipts:
        values += [receipt.day, receipt.quantity]
    return values


def clock_input_sources(request: ClockRequest) -> list[Source]:
    return [value.source for value in _input_values(request)]


def clock_input_sources_by_ref(request: ClockRequest) -> dict[tuple[str, str], Source]:
    """The `input_sources` map for `build_trace`: each input record's source, never assumed."""
    sources: dict[tuple[str, str], Source] = {}
    for value in _input_values(request):
        key = (value.ref.kind, value.ref.id)
        if sources.setdefault(key, value.source) != value.source:
            raise ValueError(f"{value.ref.kind} {value.ref.id!r} is given two sources")
    return sources


def day_projections(result: _ClockResult) -> list[DayProjection]:
    return [
        DayProjection(
            day=row.day, receipts=row.receipts, demand=row.demand, demand_met=row.demand_met,
            unmet_demand=row.unmet_demand, end_of_day_inventory=row.end_of_day_inventory,
        )
        for row in result.projection
    ]


def inventory_impact(
    request: ClockRequest, result: _ClockResult, entries: Mapping[str, TraceEntry], *, prefix: str,
) -> InventoryImpact:
    """The Clock's outputs at `prefix`, each carrying the provenance of its entry in `entries` (by output_ref)."""
    empty = result.horizon_empty

    def value(tokens: tuple[str, ...], raw: Any, unit: str, null_meaning: NullMeaning | None = None) -> "TracedValue[Any]":
        return traced_from_entry(entries[prefix + json_pointer(*tokens)], raw, unit=unit, basis=Basis.DERIVED,
                                 null_meaning=null_meaning if raw is None else None)

    event = "empty_horizon" if empty else "does_not_occur"
    needed = "empty_horizon" if empty else "not_needed"
    return InventoryImpact(
        horizon=Horizon.model_validate(horizon_json(result)),
        projection=day_projections(result),
        ignored_receipts=[IgnoredReceipt(day=day, quantity=quantity) for day, quantity in result.ignored_receipts],
        days_of_cover=value(("days_of_cover",), result.days_of_cover, "day", "unbounded"),
        breach_day=value(("breach_day",), result.breach_day, "day", event),
        stockout_day=value(("stockout_day",), result.stockout_day, "day", event),
        last_fully_covered_day=value(("last_fully_covered_day",), result.last_fully_covered_day, "day",
                                     "empty_horizon" if empty else "does_not_occur"),
        uncovered_days=value(("uncovered_days",), result.uncovered_days, "day"),
        total_unmet_demand=value(("total_unmet_demand",), result.total_unmet_demand, "inventory_units"),
        min_end_of_day_inventory=value(("min_end_of_day_inventory",), result.min_end_of_day_inventory,
                                       "inventory_units", "empty_horizon"),
        extra_to_avoid_stockout=ExtraUnits(
            quantity=value(("extra_to_avoid_stockout", "quantity"), result.extra_to_avoid_stockout, "inventory_units"),
            needed_by_day=value(("extra_to_avoid_stockout", "needed_by_day"),
                                result.extra_to_avoid_stockout_needed_by, "day", needed)),
        extra_to_maintain_safety_stock=ExtraUnits(
            quantity=value(("extra_to_maintain_safety_stock", "quantity"), result.extra_to_maintain_safety_stock,
                           "inventory_units"),
            needed_by_day=value(("extra_to_maintain_safety_stock", "needed_by_day"),
                                result.extra_to_maintain_safety_stock_needed_by, "day", needed)),
        prevents_stockout=result.prevents_stockout,
        maintains_safety_stock=result.maintains_safety_stock,
        receipt_timing="start_of_day",
        clock_conventions_version=CLOCK_CONVENTIONS_VERSION,
        source=propagate_source(clock_input_sources(request)),
    )


def unknown_inventory_impact(
    reason: str, cause: Sequence[SupportingInput], cause_sources: Sequence[Source],
) -> UnknownInventoryImpact:
    """For callers whose arrival day is unknown: a placeholder naming its cause (T-4b).

    `cause_sources` are the sources of the cause's records; with no cause the
    source cannot be determined, and none is invented (D-E2 open).
    """
    return UnknownInventoryImpact(status="unknown", reason=reason, source=propagate_source(cause_sources),
                                  supporting_inputs=list(cause))
