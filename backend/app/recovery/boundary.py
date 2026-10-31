"""Contract boundary of the Recovery Planner (AGENT_CONTRACTS.md §6.3 to §6.5, §8.3; owner decisions D1, D4).

`run_planner_request` runs the unchanged kernel on a validated `PlannerRequest`,
reading each contract `TransportEstimate` through a small view of the fields the
kernel uses. `planner_trace_drafts` (in `trace`) describes the outputs; once the
caller has built the run's trace from them, together with the TTCE's, the
`planner_result` assembles the `PlannerResult`:

- an evaluable candidate's arrival, cost, flags, and `resulting_*` values repeat
  the TTCE and Clock values exactly (aliases), and its inventory impact is the
  Clock's under the candidate's prefix;
- a supply option's arrival day and cost echo its record (D1); its flags and
  `resulting_*` values repeat its own Clock run (the current plan's A plus the
  option as a receipt), under the candidate's prefix;
- a candidate that cannot be evaluated has an `UnknownInventoryImpact` and
  placeholder results naming the cause: unknown for unknown transit or, for a
  supply option, an unknown current-plan A; not applicable for an excluded
  alternative;
- with no candidates the result is `no_candidates` and cost comparability is
  null: no ranking was applied (D4).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.engines.stockout.boundary import inventory_impact
from app.models.common import Basis, CandidateKind, EstimateStatus, Source
from app.models.inventory import UnknownInventoryImpact
from app.models.provenance import InputRef, InputValue, SupportingInput, TracedValue, propagate_source
from app.models.recovery import (
    CandidateEvaluation,
    CostComparability,
    PlannerRequest,
    PlannerResult,
    RankingKeys,
    SupplyRef,
    TransportRef,
)
from app.models.supply import SupplyOption
from app.models.traces import TraceEntry, echo_from, placeholder_from
from app.models.transport import TransportEstimate
from app.recovery.inputs import UNKNOWN, _PlannerRequest, _SupplyOption
from app.recovery.planner import _plan_candidates, _PlannerResult, _RankedCandidate
from app.recovery.supply import arrival_cause, require_arrival, supply_clock_request
from app.recovery.trace import Layout, candidate_clock_request, evaluability_cause


@dataclass(frozen=True)
class _CostView:
    total: int | None
    currency: str | None
    total_basis: Basis


@dataclass(frozen=True)
class _EstimateView:
    """The fields of a contract `TransportEstimate` the Planner kernel reads."""

    profile_id: str
    status: EstimateStatus
    status_reason: str | None
    is_current_plan: bool
    arrival_day: int | None
    cost: _CostView | None


def _view(estimate: TransportEstimate) -> _EstimateView:
    cost = estimate.cost
    total = None if cost is None or cost.total.value is None else cost.total.value.amount_minor
    return _EstimateView(
        profile_id=estimate.profile_id, status=estimate.status, status_reason=estimate.status_reason,
        is_current_plan=estimate.is_current_plan, arrival_day=estimate.arrival_day.value,
        cost=None if cost is None else _CostView(total=total, currency=cost.currency, total_basis=cost.total.basis),
    )


def planner_kernel_request(request: PlannerRequest) -> _PlannerRequest:
    baseline = request.baseline_arrival
    return _PlannerRequest(
        baseline_arrival_day=baseline.value,
        baseline_arrival_unknown_reason=baseline.unknown_reason if baseline.value is None else None,
        opening_inventory=request.opening_inventory.value,  # type: ignore[arg-type]
        daily_demand=request.daily_demand.value,  # type: ignore[arg-type]
        safety_stock=request.safety_stock.value,  # type: ignore[arg-type]
        scheduled_receipts=tuple((r.day.value, r.quantity.value) for r in request.scheduled_receipts),  # type: ignore[misc]
        transport_estimates=tuple(_view(estimate) for estimate in request.transport_estimates),
        supply_options=tuple(
            _SupplyOption(option.option_id, option.option_type, option.quantity, option.arrival_day,
                          UNKNOWN if option.cost == "unknown" else (option.cost.amount_minor, option.cost.currency),
                          option.basis)
            for option in request.supply_options),
    )


def run_planner_request(request: PlannerRequest) -> _PlannerResult:
    return _plan_candidates(planner_kernel_request(request))


def planner_input_sources(request: PlannerRequest) -> dict[tuple[str, str], Source]:
    """The baseline inventory's record sources, for `build_trace` (merged with the TTCE's by the caller)."""
    values: list[InputValue[object] | SupplyOption] = [
        request.opening_inventory, request.daily_demand, request.safety_stock, request.supply_option_list,
        *request.supply_options]
    for receipt in request.scheduled_receipts:
        values += [receipt.day, receipt.quantity]
    sources: dict[tuple[str, str], Source] = {}
    for value in values:
        if sources.setdefault((value.ref.kind, value.ref.id), value.source) != value.source:
            raise ValueError(f"{value.ref.kind} {value.ref.id!r} is given two sources")
    return sources


def _echo(option: SupplyOption, name: str, unit: str | None) -> "TracedValue[Any]":
    """A field of a supply option's record, echoed (D1, T-3)."""
    value = getattr(option, name)
    raw = value if isinstance(value, (int, str)) else value.model_dump(mode="json")
    return echo_from(InputRef(kind=option.ref.kind, id=option.ref.id, path=(option.ref.path or "") + "/" + name),
                     value=raw, unit=unit,
                     basis=option.basis, source=option.source,
                     unknown_reason=f"{option.option_id}: the option's {name} is unknown" if raw == "unknown" else None)


class _CandidateAssembly:
    def __init__(self, request: PlannerRequest, entries: Mapping[str, TraceEntry], sources: Mapping[tuple[str, str], Source],
                 layout: Layout, arrival: "InputValue[Any] | None") -> None:
        self.request, self.entries, self.sources, self.layout = request, entries, sources, layout
        self.estimates = {estimate.profile_id: estimate for estimate in request.transport_estimates}
        self.options = {option.option_id: option for option in request.supply_options}
        self.arrival = require_arrival(request, arrival) if self.options else None

    def source_of(self, cause: list[SupportingInput]) -> Source:
        found = []
        for item in cause:
            if item.ref.kind == "run_output":
                found.append(self.entries[item.ref.path or ""].source)
            elif item.ref.kind != "config":
                found.append(self.sources[(item.ref.kind, item.ref.id)])
        return propagate_source(found)

    def placeholder(self, cause: list[SupportingInput], unit: str, unknown_reason: str | None) -> "TracedValue[Any]":
        bare = [SupportingInput(ref=c.ref, basis=c.basis, value=c.value, rule_ids=[]) for c in cause]
        return placeholder_from(bare, source=self.source_of(bare), unit=unit, unknown_reason=unknown_reason)

    def key_values(self, ranked: _RankedCandidate) -> RankingKeys:
        keys = ranked.ranking_keys
        assert keys is not None
        return RankingKeys(
            k1_prevents_stockout=keys.k1_prevents_stockout, k2_maintains_safety_stock=keys.k2_maintains_safety_stock,
            k3_total_unmet=keys.k3_total_unmet, k4_arrival_day=keys.k4_arrival_day,
            k5_cost="unknown" if keys.k5_cost is None else keys.k5_cost, k6_candidate_id=keys.k6_candidate_id)

    def key_sources(self, cid: str) -> list[Source]:
        return [self.entries[self.layout.candidate(cid, "ranking_key_values", name)].source for name in RankingKeys.model_fields]

    def build_supply(self, ranked: _RankedCandidate) -> CandidateEvaluation:
        evaluation, cid = ranked.evaluation, ranked.evaluation.candidate_id
        option, arrival = self.options[cid], self.arrival
        assert arrival is not None
        arrival_day, cost = _echo(option, "arrival_day", "day"), _echo(option, "cost", "minor_units")
        sources = [arrival_day.source, cost.source, self.entries[self.layout.candidate(cid, "rank")].source]
        common = {"candidate_id": cid, "candidate_kind": CandidateKind.SUPPLY_OPTION,
                  "source_ref": SupplyRef(option_id=cid), "is_current_plan": False, "arrival_day": arrival_day,
                  "cost": cost}
        if evaluation.evaluable:
            assert evaluation.inventory_impact is not None
            clock = supply_clock_request(self.request, option, arrival)
            impact = inventory_impact(clock, evaluation.inventory_impact, self.entries,
                                      prefix=self.layout.candidate(cid, "inventory_impact"))
            sources += [impact.source, *self.key_sources(cid)]
            return CandidateEvaluation(
                **common, evaluable=True, not_ranked_reason=None, inventory_impact=impact,
                prevents_stockout=impact.prevents_stockout, maintains_safety_stock=impact.maintains_safety_stock,
                resulting_breach_day=impact.breach_day, resulting_stockout_day=impact.stockout_day,
                resulting_total_unmet_demand=impact.total_unmet_demand, ranking_key_values=self.key_values(ranked),
                rank=ranked.rank, source=propagate_source(sources))
        reason = evaluation.not_ranked_reason
        assert reason is not None
        cause = arrival_cause(arrival, "cause")
        bare = [SupportingInput(ref=c.ref, basis=c.basis, value=c.value, rule_ids=[]) for c in cause]
        impact_placeholder = UnknownInventoryImpact(status="unknown", reason=reason, source=self.source_of(bare),
                                                    supporting_inputs=bare)
        sources.append(impact_placeholder.source)
        return CandidateEvaluation(
            **common, evaluable=False, not_ranked_reason=reason, inventory_impact=impact_placeholder,
            prevents_stockout=None, maintains_safety_stock=None,
            resulting_breach_day=self.placeholder(cause, "day", reason),
            resulting_stockout_day=self.placeholder(cause, "day", reason),
            resulting_total_unmet_demand=self.placeholder(cause, "inventory_units", reason),
            ranking_key_values=None, rank=None, source=propagate_source(sources))

    def build(self, ranked: _RankedCandidate) -> CandidateEvaluation:
        evaluation, cid = ranked.evaluation, ranked.evaluation.candidate_id
        if cid in self.options:
            return self.build_supply(ranked)
        estimate = self.estimates[cid]
        rank_entry = self.entries[self.layout.candidate(cid, "rank")]
        sources = [estimate.arrival_day.source, rank_entry.source]
        if evaluation.evaluable:
            assert evaluation.inventory_impact is not None and estimate.cost is not None
            clock = candidate_clock_request(self.request, estimate, self.layout)
            impact = inventory_impact(clock, evaluation.inventory_impact, self.entries,
                                      prefix=self.layout.candidate(cid, "inventory_impact"))
            key_values = self.key_values(ranked)
            sources += [impact.source, estimate.cost.total.source, *self.key_sources(cid)]
            return CandidateEvaluation(
                candidate_id=cid, candidate_kind=CandidateKind.TRANSPORT_ALTERNATIVE,
                source_ref=TransportRef(profile_id=cid), is_current_plan=evaluation.is_current_plan, evaluable=True,
                not_ranked_reason=None, arrival_day=estimate.arrival_day, inventory_impact=impact,
                prevents_stockout=impact.prevents_stockout, maintains_safety_stock=impact.maintains_safety_stock,
                resulting_breach_day=impact.breach_day, resulting_stockout_day=impact.stockout_day,
                resulting_total_unmet_demand=impact.total_unmet_demand, cost=estimate.cost.total,
                ranking_key_values=key_values, rank=ranked.rank, source=propagate_source(sources),
            )
        reason = evaluation.not_ranked_reason
        assert reason is not None
        cause = evaluability_cause(estimate, self.layout, "cause")
        excluded = estimate.status == EstimateStatus.EXCLUDED
        unknown_reason = None if excluded else reason

        def result(unit: str) -> "TracedValue[Any]":
            return self.placeholder(cause, unit, unknown_reason)

        cost = estimate.cost.total if estimate.cost is not None else result("minor_units")
        bare = [SupportingInput(ref=c.ref, basis=c.basis, value=c.value, rule_ids=[]) for c in cause]
        impact_placeholder = UnknownInventoryImpact(status="unknown", reason=reason, source=self.source_of(bare),
                                                    supporting_inputs=bare)
        sources += [cost.source, impact_placeholder.source]
        return CandidateEvaluation(
            candidate_id=cid, candidate_kind=CandidateKind.TRANSPORT_ALTERNATIVE, source_ref=TransportRef(profile_id=cid),
            is_current_plan=evaluation.is_current_plan, evaluable=False, not_ranked_reason=reason,
            arrival_day=estimate.arrival_day, inventory_impact=impact_placeholder, prevents_stockout=None,
            maintains_safety_stock=None, resulting_breach_day=result("day"), resulting_stockout_day=result("day"),
            resulting_total_unmet_demand=result("inventory_units"), cost=cost, ranking_key_values=None, rank=None,
            source=propagate_source(sources),
        )


def planner_result(
    request: PlannerRequest, result: _PlannerResult, entries: Mapping[str, TraceEntry],
    sources: Mapping[tuple[str, str], Source], *, prefix: str, ttce_prefix: str,
    arrival: "InputValue[Any] | None" = None,
) -> PlannerResult:
    """The Planner's outputs at `prefix`; `sources` are the input record sources used to build the trace.

    `arrival` is the read of the current plan's A, required when there are supply options.
    """
    assembly = _CandidateAssembly(request, entries, sources, Layout(prefix, ttce_prefix), arrival)
    costs = result.cost_comparability
    return PlannerResult(
        status=result.status,
        candidates={r.evaluation.candidate_id: assembly.build(r) for r in result.candidates},
        cost_comparability=CostComparability(comparable=costs.comparable, currencies=list(costs.currencies),
                                             note=costs.note) if result.candidates else None,
    )
