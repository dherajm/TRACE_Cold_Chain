"""`transport_disruption` run: TTCE → baseline arrival → baseline Clock → Recovery Planner (contracts §3.6; ADR-04).

M8 batch 8A. The analyzer composes the engines into `AnalyzerRunOutput` and the
trace drafts behind it. Its input, `TransportRunInputs`, is the analyzer's
resolved form of its inputs; mapping the workspace's effective inputs and the
simulated reference data onto it is the next batch (8B), so this module never
reads facts, files, or adapters.

One run has one trace (L-2), but the Planner reads the TTCE's traced estimates,
so the trace is built in steps. The caller injects `build`, which turns all
drafts so far (its own earlier drafts, such as derivations, first) into trace
entries with the run's rule registry; this package does not import `app.traces`
or know the run's other rule owners. The caller then adds compliance and the
recommendation, and builds the final trace from `TransportRun.drafts`.

Baseline arrival (FR-TRN-03): with a route plan whose current plan is a route
profile, the TTCE's current-plan arrival (an alias). Otherwise the caller's
`direct_arrival`: a fact reference (a direct input, echoed) or a `run_output`
reference to a derived input (an alias of its SEN-DER-01 output). A derived fact
is never read by its fact ID. Both a current plan and a direct arrival is a
conflict for the clarification loop (FR-SEN-11, EC-SEN-15), refused here.

Candidates are the TTCE's alternatives and the declared supply options (D1).
The declared supply-option list is an input of its own, so a run with no route
plan and an explicitly empty list is a `no_candidates` result, not an error
(D4, EC-REC-01). Supply options are evaluated at the current plan's A, read
exactly as the baseline Clock reads it. A route plan always carries its
shipment, whose values may be "unknown" (D3).
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.engines.stockout.boundary import (
    clock_input_sources_by_ref,
    inventory_impact,
    run_clock_request,
    unknown_inventory_impact,
)
from app.engines.stockout.trace import clock_trace_drafts
from app.engines.ttce.boundary import run_ttce_request, ttce_input_sources, ttce_result
from app.analyzers.transport_disruption.inputs import (
    RunInputsInvalid,
    direct_arrival,
    fact_input,
    rule_pack_selection,
    scheduled_receipts,
    supply_options,
    transport_request,
    with_dataset,
)
from app.engines.ttce.trace import ttce_trace_drafts
from app.models.common import Basis, ContractModel, Source
from app.models.inventory import ClockReceipt, ClockRequest, InventoryImpact, UnknownInventoryImpact
from app.models.compliance import RulePackConfig
from app.models.output_layout import baseline_impact, derived_input
from app.models.reference import ReferenceData
from app.models.workspace import EffectiveInputs
from app.models.provenance import InputRef, InputValue, SupportingInput, TracedValue
from app.models.recovery import PlannerRequest
from app.models.run_outputs import NO_ROUTE_PLAN_NOTE, AnalyzerRunOutput, RulePackSelection
from app.models.supply import SupplyOption
from app.models.traces import TraceDraft, TraceEntry, echo_from, trace_id_for, traced_from_entry
from app.models.transport import TransportEstimate, TtceResult
from app.models.ttce_request import TtceRequest
from app.models.versions import VersionSet
from app.recovery.boundary import planner_input_sources, planner_result, run_planner_request
from app.recovery.trace import Layout, candidate_clock_request, evaluability_cause, planner_trace_drafts

TRANSPORT_PREFIX = "/analyzer_output/transport_estimates"
RECOVERY_PREFIX = "/analyzer_output/recovery"

Sources = Mapping[tuple[str, str], Source]
# Builds trace entries from every draft so far (earlier drafts first), with the run's rule registry.
TraceBuild = Callable[[Sequence[TraceDraft], Sources], Mapping[str, TraceEntry]]


class TransportRunError(ValueError):
    """The run inputs contradict each other; nothing is computed or guessed."""


class TransportRunInputs(ContractModel):
    """The analyzer's resolved inputs for one run (M8 batch 8A; mapped from effective inputs in 8B)."""

    transport: TtceRequest | None  # null without a route plan (FR-TRN-09)
    direct_arrival: InputValue[Any] | None  # the current plan's A when it is not a TTCE route profile
    opening_inventory: InputValue[Any]
    daily_demand: InputValue[Any]
    safety_stock: InputValue[Any]
    scheduled_receipts: list[ClockReceipt]
    supply_option_list: InputValue[list[str]]  # the declared option IDs; an explicit empty list is a fact (D4)
    supply_options: list[SupplyOption]  # one record per declared option (D1)
    rule_pack_selection: list[RulePackSelection]
    versions: VersionSet


@dataclass(frozen=True)
class TransportRun:
    output: AnalyzerRunOutput
    drafts: tuple[TraceDraft, ...]  # this analyzer's drafts, in order; the caller's earlier drafts are not repeated
    input_sources: dict[tuple[str, str], Source]  # the sources of every record these drafts read


def _current_plan(transport: TtceResult | None) -> TransportEstimate | None:
    current = [e for e in (transport.alternatives.values() if transport else ()) if e.is_current_plan]
    if len(current) > 1:
        raise TransportRunError("more than one alternative is marked as the current plan")
    return current[0] if current else None


def _arrival_value(arrival: "InputValue[Any]") -> "TracedValue[Any]":
    """The baseline arrival from a direct input (an echo) or a derived input (an alias of its SEN-DER-01 output)."""
    if arrival.ref.kind == "run_output":
        if arrival.value == "unknown" or arrival.basis != Basis.DERIVED:
            raise TransportRunError("a run_output arrival must be a known derived input")
        return TracedValue(value=arrival.value, null_meaning=None, unit="day", basis=Basis.DERIVED, source=arrival.source,
                           supporting_inputs=list(arrival.supporting_inputs),
                           basis_summary=dict(Counter(item.basis for item in arrival.supporting_inputs)),
                           trace_id=arrival.ref.id, unknown_reason=None)
    if arrival.basis == Basis.DERIVED:
        raise TransportRunError("a derived arrival is read through its SEN-DER-01 output, not by its fact ID")
    return echo_from(arrival.ref, value=arrival.value, unit="day", basis=arrival.basis, source=arrival.source,
                     unknown_reason="the current plan's arrival day is unknown" if arrival.value == "unknown" else None)


def run_transport(inputs: TransportRunInputs, *, prior: Sequence[TraceDraft], prior_sources: Sources,
                  build: TraceBuild) -> TransportRun:
    """One analyzer run. `prior` are the caller's earlier drafts (derivations); `build` makes entries from drafts."""
    layout = Layout(RECOVERY_PREFIX, TRANSPORT_PREFIX)
    sources: dict[tuple[str, str], Source] = dict(prior_sources)
    drafts: list[TraceDraft] = []
    transport = None
    if inputs.transport is not None:
        kernel = run_ttce_request(inputs.transport)
        drafts += ttce_trace_drafts(inputs.transport, kernel, prefix=TRANSPORT_PREFIX)
        sources.update(ttce_input_sources(inputs.transport))
        transport = ttce_result(inputs.transport, kernel, build([*prior, *drafts], sources), prefix=TRANSPORT_PREFIX)

    current = _current_plan(transport)
    if current is not None and inputs.direct_arrival is not None:
        raise TransportRunError("a direct arrival and a route-plan arrival are both given; the conflict is resolved "
                                "in clarification, never here (FR-SEN-11, EC-SEN-15)")
    if current is None and inputs.direct_arrival is None:
        raise TransportRunError("the current plan's arrival has no source: no current route profile and no direct arrival")
    if current is not None and current.arrival_day.trace_id is None:
        raise TransportRunError(
            f"the current plan {current.profile_id} is excluded ({current.status_reason}), so its arrival is never "
            "estimated and the baseline has no Day A; the spec does not define this case (owner decision needed)")
    arrival = current.arrival_day if current is not None else _arrival_value(inputs.direct_arrival)  # type: ignore[arg-type]

    planner_request = PlannerRequest(
        baseline_arrival=arrival, opening_inventory=inputs.opening_inventory, daily_demand=inputs.daily_demand,
        safety_stock=inputs.safety_stock, scheduled_receipts=inputs.scheduled_receipts,
        transport_estimates=list(transport.alternatives.values()) if transport else [],
        supply_option_list=inputs.supply_option_list, supply_options=inputs.supply_options)
    sources.update(planner_input_sources(planner_request))
    read_a = _arrival_read(current, inputs.direct_arrival, layout) if inputs.supply_options else None

    clock = _baseline_clock(planner_request, current, inputs.direct_arrival, layout)
    clock_kernel = None
    if clock is not None:
        clock_kernel = run_clock_request(clock)
        if isinstance(clock_kernel, list):
            raise TransportRunError(f"the baseline Clock refused its inputs: {clock_kernel}")
        drafts += clock_trace_drafts(clock, clock_kernel, prefix=baseline_impact())
        sources.update(clock_input_sources_by_ref(clock))

    planner_kernel = run_planner_request(planner_request)
    profiles = {p.profile_id: p for p in inputs.transport.route_profiles} if inputs.transport else {}
    drafts += planner_trace_drafts(planner_request, planner_kernel, profiles, prefix=RECOVERY_PREFIX,
                                   ttce_prefix=TRANSPORT_PREFIX, arrival=read_a)
    entries = build([*prior, *drafts], sources)
    recovery = planner_result(planner_request, planner_kernel, entries, sources, prefix=RECOVERY_PREFIX,
                              ttce_prefix=TRANSPORT_PREFIX, arrival=read_a)
    impact: InventoryImpact | UnknownInventoryImpact
    if clock is not None and clock_kernel is not None:
        impact = inventory_impact(clock, clock_kernel, entries, prefix=baseline_impact())
    else:
        impact = _unknown_impact(current, inputs.direct_arrival, layout, entries, sources)
    output = AnalyzerRunOutput(
        transport_estimates=transport, transport_section_note=None if transport else NO_ROUTE_PLAN_NOTE,
        baseline_arrival=arrival, baseline_impact=impact, recovery=recovery,
        rule_pack_selection=inputs.rule_pack_selection, versions=inputs.versions)
    return TransportRun(output, tuple(drafts), {k: v for k, v in sources.items() if k not in prior_sources})


def run(inputs: EffectiveInputs, data: ReferenceData, *, prior: Sequence[TraceDraft], prior_sources: Sources,
        build: TraceBuild, rule_pack: RulePackConfig, versions: VersionSet) -> tuple[TransportRun, TransportRunInputs]:
    """Contracts §3.4 `run(inputs, data)` (M8 batch 8B): map the effective inputs and reference data, then run.

    `prior` are the caller's SEN-DER-01 drafts (a derived arrival is read through them); `build` and the
    registry stay with the caller, as for `run_transport`. Returns the run and the inputs it was given.
    """
    entries = build(prior, prior_sources) if prior else {}
    pointer = derived_input("new_arrival_day")
    arrival_fact, entry = inputs.get("new_arrival_day"), entries.get(pointer)
    derived = {}
    if arrival_fact is not None and entry is not None and entry.intermediate_values.get("fact_id") == arrival_fact.fact_id:
        derived["new_arrival_day"] = traced_from_entry(entry, arrival_fact.value, unit="day", basis=Basis.DERIVED)
    transport = transport_request(inputs, data)
    listed, options = supply_options(inputs, route_plan=transport is not None)
    resolved = TransportRunInputs(
        transport=transport, direct_arrival=direct_arrival(inputs, derived, pointer),
        opening_inventory=fact_input(_required(inputs, "opening_inventory")),
        daily_demand=fact_input(_required(inputs, "daily_demand")),
        safety_stock=fact_input(_required(inputs, "safety_stock")), scheduled_receipts=scheduled_receipts(inputs),
        supply_option_list=listed, supply_options=options, rule_pack_selection=rule_pack_selection(rule_pack),
        versions=with_dataset(versions, data))
    return run_transport(resolved, prior=prior, prior_sources=prior_sources, build=build), resolved


def _required(inputs: EffectiveInputs, name: str) -> Any:
    fact = inputs.get(name)
    if fact is None:
        raise RunInputsInvalid(f"{name} is required (spec §10.4)")
    return fact


def _arrival_read(current: TransportEstimate | None, direct: "InputValue[Any] | None", layout: Layout) -> "InputValue[Any]":
    """How the current plan's A is read, for supply options: as the baseline Clock reads it, "unknown" included."""
    if current is None:
        assert direct is not None
        return direct
    arrival = current.arrival_day
    if arrival.trace_id is None:
        raise TransportRunError("the current plan was never estimated (excluded), so supply options have no Day A")
    pointer = layout.alternative(current.profile_id, "arrival_day")
    return InputValue(value="unknown" if arrival.value is None else arrival.value, basis=arrival.basis,
                      source=arrival.source, ref=InputRef(kind="run_output", id=trace_id_for(pointer), path=pointer),
                      supporting_inputs=list(arrival.supporting_inputs), assumption_kind=None, rationale=None,
                      evidence_ids=[])


def _baseline_clock(request: PlannerRequest, current: TransportEstimate | None, direct: "InputValue[Any] | None",
                    layout: Layout) -> ClockRequest | None:
    """The Clock request for the current plan, or None when its arrival is unknown (the impact is then Unknown)."""
    if current is not None:
        return candidate_clock_request(request, current, layout) if current.arrival_day.value is not None else None
    assert direct is not None
    if direct.value == "unknown":
        return None
    return ClockRequest(opening_inventory=request.opening_inventory, daily_demand=request.daily_demand,
                        safety_stock=request.safety_stock, arrival_day=direct, receipts=request.scheduled_receipts)


def _unknown_impact(current: TransportEstimate | None, direct: "InputValue[Any] | None", layout: Layout,
                    entries: Mapping[str, TraceEntry], sources: Sources) -> UnknownInventoryImpact:
    """The baseline impact when the current plan's arrival is unknown: a placeholder naming its cause (T-4b)."""
    if current is not None:
        cause = [c.model_copy(update={"rule_ids": []}) for c in evaluability_cause(current, layout, "cause")]
        reason = current.status_reason or "the current plan's arrival is unknown"
    else:
        assert direct is not None
        cause = [SupportingInput(ref=direct.ref, basis=direct.basis, value=direct.value, rule_ids=[])]
        reason = "the current plan's arrival day is unknown"
    cause_sources = [entries[c.ref.path or ""].source if c.ref.kind == "run_output" else sources[(c.ref.kind, c.ref.id)]
                     for c in cause]
    return unknown_inventory_impact(reason, cause, cause_sources)
