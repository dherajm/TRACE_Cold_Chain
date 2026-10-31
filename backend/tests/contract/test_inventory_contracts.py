"""Stock-out Clock contract boundary (AGENT_CONTRACTS.md §5.3, §5.4; CLAUDE.md §3, §9.1, §9.2).

The kernel is unchanged; these tests run it through `ClockRequest` and check the
golden values survive, inputs are validated, and sources propagate.
"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.engines.stockout.boundary import clock_input_sources, day_projections, run_clock_request, unknown_inventory_impact
from app.engines.stockout.clock import _ClockResult
from app.models.common import Basis, Source
from app.models.inventory import ClockReceipt, ClockRequest, DayProjection, UnknownInventoryImpact
from app.models.provenance import InputRef, InputValue, SupportingInput, propagate_source

INSULIN_END_OF_DAY = [3780, 3360, 2940, 2520, 2100, 1680, 1260, 840, 420, 0, 0]


def value(v: Any, source: Source = Source.SIMULATED, fact_id: str = "F-1") -> InputValue[Any]:
    basis = Basis.SIMULATED if source == Source.SIMULATED else Basis.USER_PROVIDED
    return InputValue(value=v, basis=basis, source=source, ref=InputRef(kind="fact", id=fact_id, path=None),
                      supporting_inputs=[], assumption_kind=None, rationale=None, evidence_ids=[])


def request(opening: Any = 4200, demand: Any = 420, safety: Any = 840, arrival: Any = 12,
            receipts: list[ClockReceipt] | None = None, source: Source = Source.SIMULATED) -> ClockRequest:
    return ClockRequest(opening_inventory=value(opening, source), daily_demand=value(demand, source),
                        safety_stock=value(safety, source), arrival_day=value(arrival, source), receipts=receipts or [])


def receipt(day: Any, quantity: Any, source: Source = Source.SIMULATED) -> ClockReceipt:
    return ClockReceipt(day=value(day, source), quantity=value(quantity, source))


def run(req: ClockRequest) -> _ClockResult:
    result = run_clock_request(req)
    assert isinstance(result, _ClockResult), result
    return result


# --- Real kernel output, numbers unchanged ------------------------------------------------------


def test_insulin_golden_values_through_the_contract() -> None:
    result = run(request())
    rows = day_projections(result)
    assert [r.end_of_day_inventory for r in rows] == INSULIN_END_OF_DAY
    assert [r.day for r in rows] == list(range(1, 12))
    assert rows[10].unmet_demand == 420 and sum(r.unmet_demand for r in rows) == 420
    assert (result.days_of_cover, result.breach_day, result.last_fully_covered_day, result.stockout_day) == (10, 9, 10, 11)
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == (420, 11)
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == (1260, 9)


@pytest.mark.parametrize(
    ("arrival", "receipts", "avoid", "maintain"),
    [
        (12, [(10, 420)], (0, None), (840, 9)),  # EC-CLK-13
        (15, [(12, 2000)], (420, 11), (1260, 9)),  # EC-CLK-14
        (12, [(12, 420)], (420, 11), (1260, 9)),  # EC-CLK-15: on Day A, ignored
    ],
)
def test_receipt_aware_cases_through_the_contract(
    arrival: int, receipts: list[tuple[int, int]], avoid: tuple[int, int | None], maintain: tuple[int, int | None],
) -> None:
    result = run(request(arrival=arrival, receipts=[receipt(d, q) for d, q in receipts]))
    assert (result.extra_to_avoid_stockout, result.extra_to_avoid_stockout_needed_by) == avoid
    assert (result.extra_to_maintain_safety_stock, result.extra_to_maintain_safety_stock_needed_by) == maintain


def test_ec_clk_16_empty_horizon_through_the_contract() -> None:
    result = run(request(opening=800, arrival=1, receipts=[receipt(1, 500)]))
    assert day_projections(result) == []
    assert (result.extra_to_avoid_stockout, result.extra_to_maintain_safety_stock) == (0, 0)


def test_day_projections_mirror_the_kernel_rows() -> None:
    result = run(request(receipts=[receipt(10, 420)]))
    rows = day_projections(result)
    assert [r.model_dump() for r in rows] == [
        {"day": k.day, "receipts": k.receipts, "demand": k.demand, "demand_met": k.demand_met,
         "unmet_demand": k.unmet_demand, "end_of_day_inventory": k.end_of_day_inventory}
        for k in result.projection
    ]
    assert rows[9].receipts == 420


# --- Validation: unknown and invalid inputs never reach the kernel -----------------------------


@pytest.mark.parametrize("field", ["opening", "demand", "safety", "arrival"])
def test_unknown_required_input_is_rejected(field: str) -> None:
    with pytest.raises(ValidationError, match="must be known"):
        request(**{field: "unknown"})


@pytest.mark.parametrize(("day", "quantity", "name"), [("unknown", 10, "receipts/0/day"), (5, "unknown", "receipts/0/quantity")])
def test_unknown_receipt_is_rejected(day: Any, quantity: Any, name: str) -> None:
    with pytest.raises(ValidationError, match=name):
        request(receipts=[receipt(day, quantity)])


@pytest.mark.parametrize(
    "changes",
    [{"opening": -1}, {"demand": -1}, {"safety": -1}, {"arrival": 0}, {"opening": 1.5}, {"opening": "4200"}, {"opening": True}],
)
def test_invalid_values_are_rejected(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        request(**changes)


def test_zero_receipt_quantity_is_allowed() -> None:
    assert [r.end_of_day_inventory for r in day_projections(run(request(receipts=[receipt(3, 0)])))] == INSULIN_END_OF_DAY


def test_trace_workflow_source_is_rejected_on_inputs() -> None:
    with pytest.raises(ValidationError, match="trace_workflow"):
        value(1, Source.TRACE_WORKFLOW)


# --- Sources ----------------------------------------------------------------------------------


def test_fixture_inputs_stay_simulated() -> None:
    req = request(receipts=[receipt(10, 420)])
    assert set(clock_input_sources(req)) == {Source.SIMULATED}
    assert propagate_source(clock_input_sources(req)) == Source.SIMULATED


def test_all_user_inputs_give_user_input() -> None:
    req = request(source=Source.USER_INPUT, receipts=[receipt(10, 420, Source.USER_INPUT)])
    assert propagate_source(clock_input_sources(req)) == Source.USER_INPUT


def test_mixed_sources_give_simulated() -> None:
    req = request(source=Source.USER_INPUT, receipts=[receipt(10, 420, Source.SIMULATED)])
    assert propagate_source(clock_input_sources(req)) == Source.SIMULATED


def test_ignored_receipts_still_contribute_their_source() -> None:
    # A receipt on Day A is read to decide it is ignored (a branch-deciding read).
    req = request(source=Source.USER_INPUT, receipts=[receipt(12, 420, Source.SIMULATED)])
    assert run(req).ignored_receipts == ((12, 420),)
    assert clock_input_sources(req)[4:] == [Source.SIMULATED, Source.SIMULATED]
    assert propagate_source(clock_input_sources(req)) == Source.SIMULATED


def test_input_sources_are_listed_in_input_order() -> None:
    req = ClockRequest(opening_inventory=value(4200, Source.USER_INPUT), daily_demand=value(420),
                       safety_stock=value(840, Source.USER_INPUT), arrival_day=value(12),
                       receipts=[receipt(10, 420, Source.USER_INPUT)])
    assert clock_input_sources(req) == [Source.USER_INPUT, Source.SIMULATED, Source.USER_INPUT, Source.SIMULATED,
                                        Source.USER_INPUT, Source.USER_INPUT]


# --- Unknown inventory impact: a placeholder that names its cause (T-4b) ---------------------

CAUSE = [SupportingInput(ref=InputRef(kind="fact", id="f-closure", path="/duration_days"), basis=Basis.USER_PROVIDED,
                         value="unknown", rule_ids=[])]


def test_unknown_impact_keeps_its_reason_cause_and_propagated_source() -> None:
    impact = unknown_inventory_impact("closure SEG-1 has unknown duration", CAUSE, [Source.USER_INPUT, Source.SIMULATED])
    assert (impact.status, impact.reason, impact.source) == ("unknown", "closure SEG-1 has unknown duration", Source.SIMULATED)
    assert impact.supporting_inputs == CAUSE
    assert unknown_inventory_impact("arrival unknown", CAUSE, [Source.USER_INPUT]).source == Source.USER_INPUT


def test_unknown_impact_with_no_sources_fails_closed() -> None:
    with pytest.raises(ValueError, match="none is invented"):
        unknown_inventory_impact("arrival unknown", CAUSE, [])


def test_unknown_impact_needs_a_cause() -> None:
    with pytest.raises(ValidationError):
        unknown_inventory_impact("arrival unknown", [], [Source.USER_INPUT])


@pytest.mark.parametrize("sources", [[Source.TRACE_WORKFLOW], [Source.SAP_HANA_CLOUD], [Source.SAP_GENAI_HUB, Source.USER_INPUT]])
def test_unknown_impact_rejects_undecided_or_workflow_sources(sources: list[Source]) -> None:
    with pytest.raises(ValueError):
        unknown_inventory_impact("arrival unknown", CAUSE, sources)


@pytest.mark.parametrize("reason", ["", "   "])
def test_unknown_impact_needs_a_reason(reason: str) -> None:
    with pytest.raises(ValidationError):
        unknown_inventory_impact(reason, CAUSE, [Source.SIMULATED])


def test_unknown_impact_model_rejects_trace_workflow_and_other_status() -> None:
    with pytest.raises(ValidationError, match="trace_workflow"):
        UnknownInventoryImpact(status="unknown", reason="r", source=Source.TRACE_WORKFLOW, supporting_inputs=CAUSE)
    with pytest.raises(ValidationError):
        UnknownInventoryImpact(status="known", reason="r", source=Source.SIMULATED, supporting_inputs=CAUSE)  # type: ignore[arg-type]


# --- DayProjection invariants, immutability, serialization ------------------------------------


def test_day_projection_demand_must_be_met_or_unmet() -> None:
    with pytest.raises(ValidationError, match="demand_met \\+ unmet_demand"):
        DayProjection(day=1, receipts=0, demand=420, demand_met=400, unmet_demand=0, end_of_day_inventory=0)


def test_contract_records_are_frozen_and_round_trip() -> None:
    req = request(receipts=[receipt(10, 420)])
    rows = day_projections(run(req))
    impact = unknown_inventory_impact("arrival unknown", CAUSE, [Source.SIMULATED])
    for model in (req, rows[0], impact):
        assert type(model).model_validate_json(model.model_dump_json()) == model
    with pytest.raises(ValidationError):
        rows[0].day = 2  # type: ignore[misc]
    with pytest.raises(ValidationError):
        req.receipts = []  # type: ignore[misc]


def test_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        DayProjection(day=1, receipts=0, demand=1, demand_met=1, unmet_demand=0, end_of_day_inventory=0, note="x")  # type: ignore[call-arg]
