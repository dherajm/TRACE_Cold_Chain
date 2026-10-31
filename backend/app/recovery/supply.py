"""Supply-option reads for the Planner's trace and contract assembly (FR-REC-02, FR-TRN-05; owner decisions D1, D4).

A supply option is evaluated with the Stock-out Clock at the current plan's A
plus the option as one receipt on its arrival day (FR-REC-02). Its values are
read from its record by path (D1). The caller supplies how Day A is read, as
the `InputValue` its baseline Clock uses: a direct input, a derived input's
`run_output`, or the current plan's TTCE arrival as a `run_output` ("unknown"
when that arrival is unknown). When A is unknown, the option cannot be
evaluated (FR-TRN-05), and its cause is that read.
"""

from typing import Any

from app.models.inventory import ClockReceipt, ClockRequest
from app.models.provenance import InputRef, InputValue, SupportingInput
from app.models.recovery import PlannerRequest
from app.models.supply import SupplyOption
from app.models.traces import value_of


class SupplyReadError(ValueError):
    """Supply options need the read of Day A, and it was not given."""


def record_input(option: SupplyOption, name: str) -> "InputValue[Any]":
    """A plain field of the option's record, as a Clock input (D1: one record, read by path)."""
    return InputValue(value=getattr(option, name), basis=option.basis, source=option.source,
                      ref=InputRef(kind=option.ref.kind, id=option.ref.id, path=(option.ref.path or "") + "/" + name), supporting_inputs=[],
                      assumption_kind=None, rationale=None, evidence_ids=[])


def require_arrival(request: PlannerRequest, arrival: "InputValue[Any] | None") -> "InputValue[Any]":
    if arrival is None:
        raise SupplyReadError("supply options are evaluated at the current plan's A; the read of A must be given")
    if (arrival.value == "unknown") != (request.baseline_arrival.value is None):
        raise SupplyReadError("the read of A must agree with the Planner's baseline arrival")
    return arrival


def arrival_cause(arrival: "InputValue[Any]", rule: str) -> list[SupportingInput]:
    """The read of Day A that decides whether a supply option can be evaluated."""
    return [SupportingInput(ref=arrival.ref, basis=arrival.basis, value=value_of(arrival), rule_ids=[rule])]


def supply_clock_request(request: PlannerRequest, option: SupplyOption, arrival: "InputValue[Any]") -> ClockRequest:
    """The Clock request for a supply option: the baseline inventory and A, plus the option as a receipt."""
    receipt = ClockReceipt(day=record_input(option, "arrival_day"), quantity=record_input(option, "quantity"))
    return ClockRequest(opening_inventory=request.opening_inventory, daily_demand=request.daily_demand,
                        safety_stock=request.safety_stock, arrival_day=arrival,
                        receipts=[*request.scheduled_receipts, receipt])
