"""Stock-out Clock traces and `InventoryImpact` (CLK-01 to CLK-08; FR-TRC-01, FR-TRC-03, FR-TRC-04; contracts §5.4, §8.3).

The kernel is unchanged: golden values must come through the trace path intact.
Every input has its own reference, so each output's inputs can be checked.
"""

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from app.dossier.canonical import canonical_json
from app.engines.stockout.boundary import (
    clock_input_sources,
    clock_input_sources_by_ref,
    inventory_impact,
    run_clock_request,
)
from app.engines.stockout.clock import _ClockResult
from app.engines.stockout.trace import clock_trace_drafts
from app.models.common import Basis, Source, json_pointer
from app.models.inventory import ClockReceipt, ClockRequest, InventoryImpact
from app.models.output_layout import baseline_impact, candidate_impact
from app.models.provenance import InputRef, InputValue, propagate_source
from app.traces.builder import Trace, build_trace
from app.traces.positions import validate_run_trace
from app.traces.registry import compose_rule_versions
from tests.unit.traces.test_registry import ALL_TABLES, versions

REGISTRY = compose_rule_versions(ALL_TABLES, versions=versions())
PREFIX = baseline_impact()
INSULIN_END_OF_DAY = [3780, 3360, 2940, 2520, 2100, 1680, 1260, 840, 420, 0, 0]

Plain = dict[str, Any]  # opening, demand, safety, arrival, receipts: [(day, quantity)], sources: {name: Source}


def iv(value: int, ref_id: str, path: str | None, source: Source) -> "InputValue[Any]":
    basis = Basis.SIMULATED if source == Source.SIMULATED else Basis.USER_PROVIDED
    return InputValue(value=value, basis=basis, source=source, ref=InputRef(kind="fact", id=ref_id, path=path),
                      supporting_inputs=[], assumption_kind=None, rationale=None, evidence_ids=[])


def request(plain: Plain) -> ClockRequest:
    src = plain.get("sources", {})

    def source(name: str) -> Source:
        return src.get(name, Source.SIMULATED)

    return ClockRequest(
        opening_inventory=iv(plain["opening"], "f-opening", None, source("opening")),
        daily_demand=iv(plain["demand"], "f-demand", None, source("demand")),
        safety_stock=iv(plain["safety"], "f-safety", None, source("safety")),
        arrival_day=iv(plain["arrival"], "f-arrival", None, source("arrival")),
        receipts=[ClockReceipt(day=iv(day, f"f-receipt-{i}", "/day", source(f"receipt-{i}")),
                               quantity=iv(quantity, f"f-receipt-{i}", "/quantity", source(f"receipt-{i}")))
                  for i, (day, quantity) in enumerate(plain["receipts"])],
    )


def insulin(**changes: Any) -> Plain:
    return {"opening": 4200, "demand": 420, "safety": 840, "arrival": 12, "receipts": [], **changes}


CASES = {
    "insulin": insulin(),
    "EC-CLK-13": insulin(receipts=[(10, 420)]),
    "EC-CLK-14": insulin(arrival=15, receipts=[(12, 2000)]),
    "EC-CLK-15": insulin(receipts=[(12, 420)]),
    "EC-CLK-16": {"opening": 800, "demand": 420, "safety": 840, "arrival": 1, "receipts": [(1, 500)]},
    "zero demand": insulin(demand=0, receipts=[(3, 10), (20, 5)]),
}


def run(plain: Plain, prefix: str = PREFIX) -> tuple[ClockRequest, _ClockResult, Trace, InventoryImpact]:
    req = request(plain)
    result = run_clock_request(req)
    assert isinstance(result, _ClockResult), result
    trace = build_trace(clock_trace_drafts(req, result, prefix=prefix), rule_versions=REGISTRY,
                        input_sources=clock_input_sources_by_ref(req))
    return req, result, trace, inventory_impact(req, result, trace.by_output_ref, prefix=prefix)


def at(name: str) -> str:
    return PREFIX + json_pointer(*name.split("/"))


def raw_inputs(trace: Trace, pointer: str) -> set[tuple[str, str | None]]:
    """The (id, path) of every record input an output reads, following run outputs transitively."""
    found: set[tuple[str, str | None]] = set()
    for item in trace.entry(pointer).inputs:
        if item.ref.kind == "run_output":
            assert item.ref.path is not None
            found |= raw_inputs(trace, item.ref.path)
        else:
            found.add((item.ref.id, item.ref.path))
    return found


# --- Golden values through the trace path --------------------------------------------------------


def test_insulin_golden_values() -> None:
    _, _, _, impact = run(CASES["insulin"])
    assert [row.end_of_day_inventory for row in impact.projection] == INSULIN_END_OF_DAY
    assert impact.projection[10].unmet_demand == 420
    assert (impact.days_of_cover.value, impact.breach_day.value, impact.last_fully_covered_day.value,
            impact.stockout_day.value) == (10, 9, 10, 11)
    assert (impact.uncovered_days.value, impact.total_unmet_demand.value, impact.min_end_of_day_inventory.value) == (1, 420, 0)
    assert (impact.extra_to_avoid_stockout.quantity.value, impact.extra_to_avoid_stockout.needed_by_day.value) == (420, 11)
    assert (impact.extra_to_maintain_safety_stock.quantity.value,
            impact.extra_to_maintain_safety_stock.needed_by_day.value) == (1260, 9)
    assert (impact.prevents_stockout, impact.maintains_safety_stock) == (False, False)
    assert (impact.horizon.last_day, impact.receipt_timing, impact.clock_conventions_version) == (11, "start_of_day", "clock-v1")


@pytest.mark.parametrize(("case", "avoid", "maintain"), [
    ("EC-CLK-13", (0, None), (840, 9)), ("EC-CLK-14", (420, 11), (1260, 9)),
    ("EC-CLK-15", (420, 11), (1260, 9)), ("EC-CLK-16", (0, None), (0, None)),
])
def test_receipt_aware_golden_values(case: str, avoid: tuple[int, int | None], maintain: tuple[int, int | None]) -> None:
    _, _, _, impact = run(CASES[case])
    assert (impact.extra_to_avoid_stockout.quantity.value, impact.extra_to_avoid_stockout.needed_by_day.value) == avoid
    assert (impact.extra_to_maintain_safety_stock.quantity.value,
            impact.extra_to_maintain_safety_stock.needed_by_day.value) == maintain


def test_null_meanings() -> None:
    _, _, _, no_stockout = run(CASES["EC-CLK-13"])
    assert (no_stockout.stockout_day.null_meaning, no_stockout.extra_to_avoid_stockout.needed_by_day.null_meaning) == (
        "does_not_occur", "not_needed")
    assert no_stockout.prevents_stockout is True
    _, _, _, empty = run(CASES["EC-CLK-16"])
    assert empty.horizon.empty and empty.projection == [] and [r.day for r in empty.ignored_receipts] == [1]
    for value in (empty.breach_day, empty.stockout_day, empty.last_fully_covered_day, empty.min_end_of_day_inventory,
                  empty.extra_to_avoid_stockout.needed_by_day, empty.extra_to_maintain_safety_stock.needed_by_day):
        assert (value.value, value.null_meaning) == (None, "empty_horizon")
    _, _, _, unbounded = run(CASES["zero demand"])
    assert (unbounded.days_of_cover.value, unbounded.days_of_cover.null_meaning) == (None, "unbounded")


# --- Entries and coverage ----------------------------------------------------------------------------


def test_every_clock_output_is_traced_once_with_its_rule() -> None:
    _, _, trace, impact = run(CASES["insulin"])
    rules = {entry.output_ref[len(PREFIX):]: entry.rule_id for entry in trace.entries}
    assert rules == {
        "/horizon": "CLK-01", "/projection": "CLK-01", "/ignored_receipts": "CLK-01", "/days_of_cover": "CLK-02",
        "/breach_day": "CLK-03", "/stockout_day": "CLK-04", "/last_fully_covered_day": "CLK-05",
        "/uncovered_days": "CLK-06", "/total_unmet_demand": "CLK-06", "/min_end_of_day_inventory": "CLK-06",
        "/extra_to_avoid_stockout/quantity": "CLK-07", "/extra_to_avoid_stockout/needed_by_day": "CLK-07",
        "/prevents_stockout": "CLK-07", "/extra_to_maintain_safety_stock/quantity": "CLK-08",
        "/extra_to_maintain_safety_stock/needed_by_day": "CLK-08", "/maintains_safety_stock": "CLK-08",
    }
    assert {entry.rule_version for entry in trace.entries} == {"clock-v1"}
    assert impact.stockout_day.trace_id == trace.entry(at("stockout_day")).trace_id


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("prefix", [PREFIX, candidate_impact("OPT-A")])
def test_outputs_and_trace_agree_at_any_prefix(case: str, prefix: str) -> None:
    _, _, trace, impact = run(CASES[case], prefix)
    document: dict[str, Any] = {"analyzer_output": {}}
    if prefix == PREFIX:
        document["analyzer_output"]["baseline_impact"] = impact.model_dump(mode="json")
    else:
        document["analyzer_output"]["recovery"] = {"candidates": {"OPT-A": {"inventory_impact": impact.model_dump(mode="json")}}}
    assert validate_run_trace(document, trace) == []


def test_intermediate_values_record_the_deficits() -> None:
    _, result, trace, _ = run(CASES["EC-CLK-14"])
    s = trace.entry(at("extra_to_avoid_stockout/quantity")).intermediate_values["stockout_deficits"]
    k = trace.entry(at("extra_to_maintain_safety_stock/quantity")).intermediate_values["safety_deficits"]
    assert [row["s"] for row in s] == list(result.stockout_deficits)  # type: ignore[index, union-attr]
    assert [row["k"] for row in k] == list(result.safety_deficits)  # type: ignore[index, union-attr]


def test_identical_requests_build_identical_traces_and_impacts() -> None:
    first, second = run(CASES["EC-CLK-14"]), run(CASES["EC-CLK-14"])
    for a, b in ((first[2].entries, second[2].entries), ([first[3]], [second[3]])):
        assert canonical_json([x.model_dump(mode="json") for x in a]) == canonical_json([x.model_dump(mode="json") for x in b])


# --- Read sets (spec §7.1: every data value the applied rules read) ---------------------------------


def test_days_of_cover_reads_only_opening_and_demand() -> None:
    _, _, trace, _ = run(CASES["EC-CLK-15"])
    assert raw_inputs(trace, at("days_of_cover")) == {("f-opening", None), ("f-demand", None)}
    _, _, zero, _ = run(CASES["zero demand"])
    assert raw_inputs(zero, at("days_of_cover")) == {("f-demand", None)}  # opening is not read when demand is 0


def test_ignored_receipt_day_is_read_but_its_quantity_only_by_ignored_receipts() -> None:
    _, _, trace, _ = run(CASES["EC-CLK-15"])  # 420 units on Day 12 = A: ignored
    assert ("f-receipt-0", "/day") in raw_inputs(trace, at("projection"))
    assert ("f-receipt-0", "/quantity") not in raw_inputs(trace, at("projection"))
    assert ("f-receipt-0", "/quantity") not in raw_inputs(trace, at("extra_to_avoid_stockout/quantity"))
    assert {("f-receipt-0", "/day"), ("f-receipt-0", "/quantity")} <= raw_inputs(trace, at("ignored_receipts"))


def test_in_horizon_receipt_quantity_is_read_by_the_projection() -> None:
    _, _, trace, _ = run(CASES["EC-CLK-13"])
    assert ("f-receipt-0", "/quantity") in raw_inputs(trace, at("projection"))


def test_empty_horizon_reads_no_flows_and_no_safety_stock() -> None:
    _, _, trace, _ = run(CASES["EC-CLK-16"])
    assert raw_inputs(trace, at("projection")) == {("f-arrival", None), ("f-receipt-0", "/day")}
    assert ("f-safety", None) not in raw_inputs(trace, at("breach_day"))
    assert raw_inputs(trace, at("last_fully_covered_day")) == {("f-arrival", None)}


EXTRACT: dict[str, Callable[[_ClockResult], Any]] = {
    "horizon": lambda r: (r.horizon_last_day, r.horizon_empty), "projection": lambda r: r.projection,
    "ignored_receipts": lambda r: r.ignored_receipts, "days_of_cover": lambda r: r.days_of_cover,
    "breach_day": lambda r: r.breach_day, "stockout_day": lambda r: r.stockout_day,
    "last_fully_covered_day": lambda r: r.last_fully_covered_day, "uncovered_days": lambda r: r.uncovered_days,
    "total_unmet_demand": lambda r: r.total_unmet_demand, "min_end_of_day_inventory": lambda r: r.min_end_of_day_inventory,
    "extra_to_avoid_stockout/quantity": lambda r: r.extra_to_avoid_stockout,
    "extra_to_avoid_stockout/needed_by_day": lambda r: r.extra_to_avoid_stockout_needed_by,
    "prevents_stockout": lambda r: r.prevents_stockout,
    "extra_to_maintain_safety_stock/quantity": lambda r: r.extra_to_maintain_safety_stock,
    "extra_to_maintain_safety_stock/needed_by_day": lambda r: r.extra_to_maintain_safety_stock_needed_by,
    "maintains_safety_stock": lambda r: r.maintains_safety_stock,
}


def perturbed(plain: Plain, ref: tuple[str, str | None]) -> Plain:
    names = {("f-opening", None): "opening", ("f-demand", None): "demand", ("f-safety", None): "safety",
             ("f-arrival", None): "arrival"}
    if ref in names:
        return {**plain, names[ref]: plain[names[ref]] + 1}
    index, field = int(ref[0].rsplit("-", 1)[1]), ref[1]
    receipts = list(plain["receipts"])
    day, quantity = receipts[index]
    receipts[index] = (day + 1, quantity) if field == "/day" else (day, quantity + 1)
    return {**plain, "receipts": receipts}


@pytest.mark.parametrize("case", sorted(CASES))
def test_inputs_an_output_does_not_list_never_change_it(case: str) -> None:
    # Exclusion sensitivity (spec §15.3): an input outside an output's read set cannot change that output.
    plain = CASES[case]
    req, result, trace, _ = run(plain)
    every_input = {(v.ref.id, v.ref.path) for v in (req.opening_inventory, req.daily_demand, req.safety_stock, req.arrival_day)}
    every_input |= {(r.day.ref.id, r.day.ref.path) for r in req.receipts} | {(r.quantity.ref.id, r.quantity.ref.path)
                                                                              for r in req.receipts}
    for name, extract in EXTRACT.items():
        for ref in every_input - raw_inputs(trace, at(name)):
            other = run_clock_request(request(perturbed(plain, ref)))
            assert isinstance(other, _ClockResult)
            assert extract(other) == extract(result), (name, ref)


# --- Sources --------------------------------------------------------------------------------------------


def test_each_value_has_the_source_of_what_it_reads() -> None:
    plain = insulin(receipts=[(12, 420)], sources={"opening": Source.USER_INPUT, "demand": Source.USER_INPUT,
                                                   "safety": Source.USER_INPUT, "arrival": Source.USER_INPUT,
                                                   "receipt-0": Source.SIMULATED})
    _, _, trace, impact = run(plain)
    assert impact.days_of_cover.source == Source.USER_INPUT  # reads no receipt
    assert impact.stockout_day.source == Source.SIMULATED  # the projection reads the ignored receipt's day
    assert trace.entry(at("horizon")).source == Source.USER_INPUT
    assert impact.source == Source.SIMULATED  # the record shows the ignored receipt


def test_fixture_inputs_stay_simulated_and_user_inputs_stay_user_input() -> None:
    assert {e.source for e in run(CASES["EC-CLK-13"])[2].entries} == {Source.SIMULATED}
    user = {name: Source.USER_INPUT for name in ("opening", "demand", "safety", "arrival", "receipt-0")}
    _, _, trace, impact = run(insulin(receipts=[(10, 420)], sources=user))
    assert {e.source for e in trace.entries} == {Source.USER_INPUT} and impact.source == Source.USER_INPUT


@pytest.mark.parametrize("case", sorted(CASES))
def test_record_source_is_propagated_over_its_entries(case: str) -> None:
    plain = {**CASES[case], "sources": {"opening": Source.USER_INPUT}}
    req, _, trace, impact = run(plain)
    assert impact.source == propagate_source(e.source for e in trace.entries) == propagate_source(clock_input_sources(req))


def test_one_record_with_two_sources_is_refused() -> None:
    req = request(insulin(receipts=[(3, 10)], sources={"receipt-0": Source.USER_INPUT}))
    data = req.model_dump(mode="json")
    data["receipts"][0]["quantity"]["source"] = "simulated"
    data["receipts"][0]["quantity"]["basis"] = "simulated"
    with pytest.raises(ValueError, match="two sources"):
        clock_input_sources_by_ref(ClockRequest.model_validate(data))


# --- InventoryImpact model -------------------------------------------------------------------------


def tampered(**changes: Any) -> dict[str, Any]:
    data = run(CASES["insulin"])[3].model_dump(mode="json")
    for path, value in changes.items():
        node = data
        *parents, leaf = path.split("/")
        for parent in parents:
            node = node[parent]
        node[leaf] = value
    return data


@pytest.mark.parametrize("changes", [
    {"prevents_stockout": True},
    {"maintains_safety_stock": True},
    {"stockout_day/trace_id": None},
    {"projection": []},
    {"horizon/empty": True},
    {"ignored_receipts": [{"day": 5, "quantity": 1}]},
    {"breach_day/basis": "user_provided"},
    {"source": "trace_workflow"},
])
def test_inconsistent_impacts_are_rejected(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        InventoryImpact.model_validate(tampered(**changes))


def test_impact_round_trips_and_is_frozen() -> None:
    impact = run(CASES["EC-CLK-14"])[3]
    assert InventoryImpact.model_validate_json(impact.model_dump_json()) == impact
    with pytest.raises(ValidationError):
        impact.prevents_stockout = True  # type: ignore[misc]
