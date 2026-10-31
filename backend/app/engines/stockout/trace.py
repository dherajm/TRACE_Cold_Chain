"""Stock-out Clock trace mapper (FR-TRC-01, FR-TRC-03; CLK-01 to CLK-08, `clock-v1`; AGENT_CONTRACTS.md §5.4).

Each output's draft lists exactly the data inputs the kernel reads for it, on
the code path the inputs take (spec §7.1: supporting inputs are every data value
the applied rules read):

- the receipt filter reads Day A and the day of every receipt, ignored ones
  included, because the day decides whether a receipt counts (spec §8.2);
- the projection and the deficits read opening inventory, daily demand, and the
  quantities of in-horizon receipts only when the horizon is not empty;
- an ignored receipt's quantity is read only by `ignored_receipts`, which shows it;
- days of cover reads opening inventory and daily demand, and only demand when
  demand is 0 (spec §8, unbounded);
- the day metrics read the projection, as a run output, and safety stock where
  a non-empty projection is compared with it.

The caller supplies the RunOutputs prefix, so the Clock never depends on the layout.
"""

from collections.abc import Sequence
from typing import Any

from app.engines.stockout.clock import _ClockResult
from app.engines.stockout.rules import CLK_01, CLK_02, CLK_03, CLK_04, CLK_05, CLK_06, CLK_07, CLK_08, CLOCK_RULE_VERSION
from app.models.common import Basis, json_pointer
from app.models.inventory import ClockRequest
from app.models.provenance import InputValue, SupportingInput
from app.models.traces import TraceDraft, run_output_input


def _read(value: "InputValue[Any]", rule: str) -> SupportingInput:
    return SupportingInput(ref=value.ref, basis=value.basis, value=value.value, rule_ids=[rule])


def _deficit_series(deficits: Sequence[int], name: str) -> list[dict[str, int]]:
    return [{"day": day, name: deficit} for day, deficit in enumerate(deficits, start=1)]


def horizon_json(result: _ClockResult) -> dict[str, Any]:
    return {"first_day": 1, "last_day": result.horizon_last_day, "empty": result.horizon_empty}


def projection_json(result: _ClockResult) -> list[dict[str, int]]:
    return [{"day": row.day, "receipts": row.receipts, "demand": row.demand, "demand_met": row.demand_met,
             "unmet_demand": row.unmet_demand, "end_of_day_inventory": row.end_of_day_inventory}
            for row in result.projection]


def clock_trace_drafts(request: ClockRequest, result: _ClockResult, *, prefix: str) -> list[TraceDraft]:
    """Drafts for every Clock output under `prefix`, in dependency order."""
    arrival = request.arrival_day.value
    projected = not result.horizon_empty
    in_horizon = [receipt for receipt in request.receipts if receipt.day.value < arrival]
    ignored = [receipt for receipt in request.receipts if receipt.day.value >= arrival]

    def at(*tokens: str) -> str:
        return prefix + json_pointer(*tokens)

    def receipt_filter(rule: str) -> list[SupportingInput]:
        return [_read(request.arrival_day, rule), *(_read(receipt.day, rule) for receipt in request.receipts)]

    def flows(rule: str) -> list[SupportingInput]:
        if not projected:
            return []
        return [_read(request.opening_inventory, rule), _read(request.daily_demand, rule),
                *(_read(receipt.quantity, rule) for receipt in in_horizon)]

    def safety(rule: str) -> list[SupportingInput]:
        return [_read(request.safety_stock, rule)] if projected else []

    def upstream(name: str, value: Any, rule: str) -> SupportingInput:
        return run_output_input(at(name), basis=Basis.DERIVED, value=value, rule_ids=[rule])

    def draft(tokens: tuple[str, ...], rule: str, inputs: list[SupportingInput], **intermediate: Any) -> TraceDraft:
        return TraceDraft(output_ref=at(*tokens), rule_id=rule, rule_version=CLOCK_RULE_VERSION, inputs=inputs,
                          intermediate_values=intermediate)

    projection = projection_json(result)
    s_series = _deficit_series(result.stockout_deficits, "s")
    k_series = _deficit_series(result.safety_deficits, "k")
    demand_only = request.daily_demand.value == 0
    cover_inputs = [_read(request.daily_demand, CLK_02)] if demand_only else [
        _read(request.opening_inventory, CLK_02), _read(request.daily_demand, CLK_02)]
    avoid_inputs = receipt_filter(CLK_07) + flows(CLK_07)
    maintain_inputs = receipt_filter(CLK_08) + flows(CLK_08) + safety(CLK_08)
    return [
        draft(("horizon",), CLK_01, [_read(request.arrival_day, CLK_01)]),
        draft(("projection",), CLK_01, receipt_filter(CLK_01) + flows(CLK_01)),
        draft(("ignored_receipts",), CLK_01,
              receipt_filter(CLK_01) + [_read(receipt.quantity, CLK_01) for receipt in ignored]),
        draft(("days_of_cover",), CLK_02, cover_inputs),
        draft(("breach_day",), CLK_03, [upstream("projection", projection, CLK_03), *safety(CLK_03)]),
        draft(("stockout_day",), CLK_04, [upstream("projection", projection, CLK_04)]),
        draft(("last_fully_covered_day",), CLK_05, [
            upstream("horizon", horizon_json(result), CLK_05),
            *([upstream("stockout_day", result.stockout_day, CLK_05)] if projected else [])]),
        draft(("uncovered_days",), CLK_06, [upstream("projection", projection, CLK_06)]),
        draft(("total_unmet_demand",), CLK_06, [upstream("projection", projection, CLK_06)]),
        draft(("min_end_of_day_inventory",), CLK_06, [upstream("projection", projection, CLK_06)]),
        draft(("extra_to_avoid_stockout", "quantity"), CLK_07, avoid_inputs, stockout_deficits=s_series),
        draft(("extra_to_avoid_stockout", "needed_by_day"), CLK_07, avoid_inputs, stockout_deficits=s_series),
        draft(("prevents_stockout",), CLK_07, avoid_inputs, stockout_deficits=s_series),
        draft(("extra_to_maintain_safety_stock", "quantity"), CLK_08, maintain_inputs, safety_deficits=k_series),
        draft(("extra_to_maintain_safety_stock", "needed_by_day"), CLK_08, maintain_inputs, safety_deficits=k_series),
        draft(("maintains_safety_stock",), CLK_08, maintain_inputs, safety_deficits=k_series),
    ]
