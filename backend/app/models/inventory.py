"""Stock-out Clock contracts (AGENT_CONTRACTS.md §5.3, §5.4; spec §8, §8.1, §8.2).

`InventoryImpact` holds the Clock's outputs at one RunOutputs prefix. Every
`TracedValue` in it is traced (its `trace_id` names the entry whose output_ref
is its position, contracts §8.3); `horizon`, `projection`, and
`ignored_receipts` are each one CLK-01 entry. The entries themselves live in
`Run.trace` only (L-2). `UnknownInventoryImpact` is a placeholder built by the
caller when the arrival day is unknown (T-4b).
"""

from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from app.models.common import ContractModel, Day, InventoryUnits, Source
from app.models.provenance import InputValue, SupportingInput, TracedValue, permitted_null_meanings, reject_workflow_source

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]

# Permitted null meanings per field (contracts §1.3 table).
EventDay = Annotated[TracedValue[Day], permitted_null_meanings("does_not_occur", "empty_horizon")]
NeverNullCount = Annotated[TracedValue[InventoryUnits], permitted_null_meanings()]


def _known(name: str, value: "InputValue[Any]") -> None:
    if value.value == "unknown":
        raise ValueError(f"{name} must be known when it reaches the Stock-out Clock (contracts §1.3, §5.2)")


class ClockReceipt(ContractModel):
    day: InputValue[Day]
    quantity: InputValue[InventoryUnits]  # zero is allowed (P-24)


class ClockRequest(ContractModel):
    opening_inventory: InputValue[InventoryUnits]
    daily_demand: InputValue[InventoryUnits]
    safety_stock: InputValue[InventoryUnits]
    arrival_day: InputValue[Day]  # never "unknown": callers build UnknownInventoryImpact instead
    receipts: list[ClockReceipt]

    @model_validator(mode="after")
    def _required_inputs_are_known(self) -> Self:
        for name in ("opening_inventory", "daily_demand", "safety_stock", "arrival_day"):
            _known(name, getattr(self, name))
        for index, receipt in enumerate(self.receipts):
            _known(f"receipts/{index}/day", receipt.day)
            _known(f"receipts/{index}/quantity", receipt.quantity)
        return self


class DayProjection(ContractModel):
    day: Day
    receipts: InventoryUnits
    demand: InventoryUnits
    demand_met: InventoryUnits
    unmet_demand: InventoryUnits
    end_of_day_inventory: InventoryUnits

    @model_validator(mode="after")
    def _demand_is_met_or_unmet(self) -> Self:
        if self.demand_met + self.unmet_demand != self.demand:
            raise ValueError("demand_met + unmet_demand must equal demand")
        return self


class Horizon(ContractModel):
    first_day: Literal[1]
    last_day: Day | None  # A − 1; null when the horizon is empty (A = 1)
    empty: bool

    @model_validator(mode="after")
    def _empty_iff_no_last_day(self) -> Self:
        if self.empty != (self.last_day is None):
            raise ValueError("the horizon is empty exactly when last_day is null")
        return self


class IgnoredReceipt(ContractModel):
    day: Day
    quantity: InventoryUnits


class ExtraUnits(ContractModel):
    quantity: NeverNullCount
    needed_by_day: Annotated[TracedValue[Day], permitted_null_meanings("not_needed", "empty_horizon")]

    @model_validator(mode="after")
    def _needed_by_iff_needed(self) -> Self:
        if self.quantity.value is not None and (self.quantity.value > 0) != (self.needed_by_day.value is not None):
            raise ValueError("needed_by_day is null exactly when the quantity is 0 (spec §8.1)")
        return self


class InventoryImpact(ContractModel):
    horizon: Horizon
    projection: list[DayProjection]
    ignored_receipts: list[IgnoredReceipt]  # receipts on or after Day A, in request order (spec §8.2)
    days_of_cover: Annotated[TracedValue[int], permitted_null_meanings("unbounded")]
    breach_day: EventDay
    stockout_day: EventDay
    last_fully_covered_day: EventDay
    uncovered_days: NeverNullCount
    total_unmet_demand: NeverNullCount
    min_end_of_day_inventory: Annotated[TracedValue[InventoryUnits], permitted_null_meanings("empty_horizon")]
    extra_to_avoid_stockout: ExtraUnits
    extra_to_maintain_safety_stock: ExtraUnits
    prevents_stockout: bool
    maintains_safety_stock: bool
    receipt_timing: Literal["start_of_day"]
    clock_conventions_version: NonBlank
    source: Source  # record level: propagated over every input the record's values read

    def _values(self) -> list[TracedValue[Any]]:
        return [self.days_of_cover, self.breach_day, self.stockout_day, self.last_fully_covered_day, self.uncovered_days,
                self.total_unmet_demand, self.min_end_of_day_inventory, self.extra_to_avoid_stockout.quantity,
                self.extra_to_avoid_stockout.needed_by_day, self.extra_to_maintain_safety_stock.quantity,
                self.extra_to_maintain_safety_stock.needed_by_day]

    @model_validator(mode="after")
    def _check_impact(self) -> Self:
        reject_workflow_source(self.source)
        if [row.day for row in self.projection] != list(range(1, (self.horizon.last_day or 0) + 1)):
            raise ValueError("projection holds exactly the horizon days, in order (Day 1 to A − 1)")
        first_ignored = (self.horizon.last_day or 0) + 1
        if any(receipt.day < first_ignored for receipt in self.ignored_receipts):
            raise ValueError("an ignored receipt falls on or after Day A")
        for value in self._values():
            if value.trace_id is None:
                raise ValueError("every Clock value is traced and carries its trace_id (contracts §8.3)")
            if value.basis != "derived":
                raise ValueError("every Clock value is derived")
            if value is not self.days_of_cover and (value.null_meaning == "empty_horizon") != (
                    self.horizon.empty and value.value is None):  # days of cover is independent of the horizon
                raise ValueError("null_meaning is 'empty_horizon' exactly for the nulls of an empty horizon")
        if self.prevents_stockout != (self.stockout_day.value is None):
            raise ValueError("prevents_stockout holds exactly when no stock-out occurs in the horizon")
        if self.maintains_safety_stock != (self.extra_to_maintain_safety_stock.quantity.value == 0):
            raise ValueError("maintains_safety_stock holds exactly when no extra units are needed for safety stock")
        return self


class UnknownInventoryImpact(ContractModel):
    """Built by the caller, never by the Clock, when the arrival day is unknown (contracts §5.4).

    A placeholder (T-4b): it names its cause, such as the unknown arrival, and its
    source is propagated over that cause.
    """

    status: Literal["unknown"]
    reason: NonBlank
    source: Source
    supporting_inputs: Annotated[list[SupportingInput], Field(min_length=1)]

    @model_validator(mode="after")
    def _source_has_data_lineage(self) -> Self:
        reject_workflow_source(self.source)
        return self
