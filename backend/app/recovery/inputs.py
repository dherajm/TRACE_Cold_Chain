"""Private Recovery Planner inputs (FR-REC-01; contracts §6.3).

Like the Stock-out Clock and TTCE kernels, these are plain structures rather
than contract models, so the Planner can run before C-10 decides `source` for
TRACE-computed values. They must not be serialized, persisted, or passed
across a component boundary (Technical Design §5.3).

Supply-option compliance attributes are not carried: only the Compliance
Engine reads them (their contract is D1, `app.models.supply`).
"""

from dataclasses import dataclass
from typing import Literal, Protocol

from app.models.common import Basis, EstimateStatus, OptionType

Unknown = Literal["unknown"]
UNKNOWN: Unknown = "unknown"

PLANNER_DUPLICATE_CANDIDATE_ID = "PLANNER_DUPLICATE_CANDIDATE_ID"
FIELD_INVALID = "FIELD_INVALID"


class PlannerContractViolation(ValueError):
    """A caller broke a precondition the orchestrator guarantees; fail closed (contracts §6.6, §12)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _CostTotal(Protocol):
    @property
    def total(self) -> int | None: ...
    @property
    def currency(self) -> str | None: ...
    @property
    def total_basis(self) -> Basis: ...


class _TransportEstimateLike(Protocol):
    """The TTCE estimate fields the Planner reads: the kernel's `_Estimate`, or a view of a contract estimate."""

    @property
    def profile_id(self) -> str: ...
    @property
    def status(self) -> EstimateStatus: ...
    @property
    def status_reason(self) -> str | None: ...
    @property
    def is_current_plan(self) -> bool: ...
    @property
    def arrival_day(self) -> int | None: ...
    @property
    def cost(self) -> _CostTotal | None: ...


@dataclass(frozen=True)
class _SupplyOption:
    option_id: str
    option_type: OptionType
    quantity: int
    arrival_day: int
    cost: tuple[int, str] | Unknown  # (amount in minor units, ISO 4217 currency)
    cost_basis: Basis


@dataclass(frozen=True)
class _PlannerRequest:
    baseline_arrival_day: int | None  # the current plan's A; None when unknown
    baseline_arrival_unknown_reason: str | None  # required when the arrival is unknown
    opening_inventory: int
    daily_demand: int
    safety_stock: int
    scheduled_receipts: tuple[tuple[int, int], ...]  # (day, quantity); may be empty
    transport_estimates: tuple[_TransportEstimateLike, ...]  # from the TTCE
    supply_options: tuple[_SupplyOption, ...]  # from the user or the adapter only
