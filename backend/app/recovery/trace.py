"""Recovery Planner trace mapper (FR-TRC-01, FR-TRC-02; REC-RANK-01 to REC-RANK-07, `recovery-planner-v1`).

Transport alternatives and supply options (D1). For each candidate, in candidate-ID order:

- an evaluable candidate's inventory impact is the Stock-out Clock's (CLK-01 to
  CLK-08) under the candidate's prefix: with the alternative's TT-09 arrival as
  A, or, for a supply option, the current plan's A plus the option as a receipt;
- REC-RANK-05 cost comparability reads every candidate's evaluability (its
  arrival, the cause of its exclusion, or for a supply option the read of A)
  and every evaluable candidate's cost;
- REC-RANK-01 to REC-RANK-06 key values read the candidate's impact flags and
  unmet demand, its arrival, its cost and the comparability, and its profile or
  option ID (a supply option's values are read from its record, D1);
- REC-RANK-07 reads, for a ranked candidate, the keys of every ranked candidate,
  and for one that cannot be evaluated, only the cause (R-1).

With no candidates nothing is ranked, so there is no draft; the result is
`no_candidates` with a null cost comparability (D4).

The caller supplies both prefixes (the PlannerResult's and the TtceResult's), so
the Planner never depends on the run-output layout, and with supply options the
read of Day A (`arrival`, see `app.recovery.supply`).
"""

from collections.abc import Mapping
from typing import Any

from app.engines.stockout.trace import clock_trace_drafts
from app.models.common import Basis, json_pointer
from app.models.inventory import ClockRequest
from app.models.provenance import InputRef, InputValue, SupportingInput, TracedValue
from app.models.recovery import PlannerRequest
from app.models.supply import SupplyOption
from app.models.traces import Inputs, TraceDraft, run_output_input, trace_id_for
from app.models.transport import TransportEstimate
from app.models.ttce_request import RouteProfile
from app.recovery.planner import _PlannerResult, _RankedCandidate
from app.recovery.rules import (
    REC_RANK_01,
    REC_RANK_02,
    REC_RANK_03,
    REC_RANK_04,
    REC_RANK_05,
    REC_RANK_06,
    REC_RANK_07,
    RECOVERY_PLANNER_VERSION,
)
from app.recovery.supply import arrival_cause, require_arrival, supply_clock_request

KEY_RULES = (("k1_prevents_stockout", REC_RANK_01), ("k2_maintains_safety_stock", REC_RANK_02),
             ("k3_total_unmet", REC_RANK_03), ("k4_arrival_day", REC_RANK_04), ("k5_cost", REC_RANK_05),
             ("k6_candidate_id", REC_RANK_06))


class Layout:
    def __init__(self, prefix: str, ttce_prefix: str) -> None:
        self.prefix, self.ttce_prefix = prefix, ttce_prefix

    def candidate(self, candidate_id: str, *tokens: str) -> str:
        return self.prefix + json_pointer("candidates", candidate_id, *tokens)

    def alternative(self, profile_id: str, *tokens: str) -> str:
        return self.ttce_prefix + json_pointer("alternatives", profile_id, *tokens)

    def comparability(self) -> str:
        return self.prefix + json_pointer("cost_comparability")


def traced_input(value: "TracedValue[Any]", pointer: str, rule: str) -> SupportingInput:
    """A read of a traced run output, with the value and basis it holds."""
    return run_output_input(pointer, basis=value.basis, value=value.model_dump(mode="json")["value"], rule_ids=[rule])


def evaluability_cause(estimate: TransportEstimate, layout: Layout, rule: str) -> list[SupportingInput]:
    """What decides whether the candidate can be evaluated: its arrival, or, for an excluded one, the exclusion."""
    arrival = estimate.arrival_day
    if arrival.trace_id is not None:
        return [traced_input(arrival, layout.alternative(estimate.profile_id, "arrival_day"), rule)]
    return [SupportingInput(ref=item.ref, basis=item.basis, value=item.value, rule_ids=[rule])
            for item in arrival.supporting_inputs]


def candidate_clock_request(request: PlannerRequest, estimate: TransportEstimate, layout: Layout) -> ClockRequest:
    """The Clock request for a transport candidate: the baseline inventory, with the alternative's arrival as A."""
    arrival = estimate.arrival_day
    pointer = layout.alternative(estimate.profile_id, "arrival_day")
    arrival_day = InputValue(value=arrival.value, basis=arrival.basis, source=arrival.source,
                             ref=InputRef(kind="run_output", id=trace_id_for(pointer), path=pointer),
                             supporting_inputs=list(arrival.supporting_inputs), assumption_kind=None, rationale=None,
                             evidence_ids=[])
    return ClockRequest(opening_inventory=request.opening_inventory, daily_demand=request.daily_demand,
                        safety_stock=request.safety_stock, arrival_day=arrival_day, receipts=request.scheduled_receipts)


def planner_trace_drafts(
    request: PlannerRequest, result: _PlannerResult, profiles: Mapping[str, RouteProfile], *, prefix: str,
    ttce_prefix: str, arrival: "InputValue[Any] | None" = None,
) -> list[TraceDraft]:
    """Drafts for every Planner output; `profiles` are the TTCE request's route profiles, by ID.

    `arrival` is the read of the current plan's A, required when there are supply options.
    """
    layout = Layout(prefix, ttce_prefix)
    estimates = {estimate.profile_id: estimate for estimate in request.transport_estimates}
    options: dict[str, SupplyOption] = {option.option_id: option for option in request.supply_options}
    read_a = require_arrival(request, arrival) if options else None
    drafts: list[TraceDraft] = []
    values: dict[str, tuple[Any, Basis]] = {}

    def emit(pointer: str, inputs: Inputs, value: Any, **intermediate: Any) -> None:
        drafts.append(TraceDraft(output_ref=pointer, rule_id=inputs.rule, rule_version=RECOVERY_PLANNER_VERSION,
                                 inputs=inputs.items(), intermediate_values=intermediate))
        values[pointer] = (value, Basis.DERIVED)

    def read(inputs: Inputs, pointer: str) -> Inputs:
        value, basis = values[pointer]
        return inputs.output(pointer, value, basis)

    candidates: list[_RankedCandidate] = list(result.candidates)
    if not candidates:
        return drafts  # no_candidates: nothing ranked, cost comparability null (D4)

    def cause(cid: str, rule: str) -> list[SupportingInput]:
        if cid in options:
            assert read_a is not None
            return arrival_cause(read_a, rule)
        return evaluability_cause(estimates[cid], layout, rule)

    for ranked in candidates:
        evaluation = ranked.evaluation
        if evaluation.evaluable:
            assert evaluation.inventory_impact is not None
            cid = evaluation.candidate_id
            if cid in options:
                assert read_a is not None
                clock = supply_clock_request(request, options[cid], read_a)
            else:
                clock = candidate_clock_request(request, estimates[cid], layout)
            drafts += clock_trace_drafts(clock, evaluation.inventory_impact, prefix=layout.candidate(cid, "inventory_impact"))

    comparability = Inputs(REC_RANK_05)
    for ranked in candidates:
        cid = ranked.evaluation.candidate_id
        comparability.extend(cause(cid, REC_RANK_05))
        if not ranked.evaluation.evaluable:
            continue
        if cid in options:
            comparability.field(options[cid], "cost")
        else:
            total = estimates[cid].cost
            if total is not None:
                comparability.add(traced_input(total.total, layout.alternative(cid, "cost", "total"), REC_RANK_05))
    costs = result.cost_comparability
    emit(layout.comparability(), comparability,
         {"comparable": costs.comparable, "currencies": list(costs.currencies), "note": costs.note})

    for ranked in candidates:
        evaluation, keys = ranked.evaluation, ranked.ranking_keys
        if keys is None:
            continue
        cid = evaluation.candidate_id
        impact = evaluation.inventory_impact
        assert impact is not None

        def impact_read(rule: str, name: str, value: Any) -> Inputs:
            return Inputs(rule).output(layout.candidate(cid, "inventory_impact", name), value)

        emit(layout.candidate(cid, "ranking_key_values", "k1_prevents_stockout"),
             impact_read(REC_RANK_01, "prevents_stockout", impact.prevents_stockout), keys.k1_prevents_stockout)
        emit(layout.candidate(cid, "ranking_key_values", "k2_maintains_safety_stock"),
             impact_read(REC_RANK_02, "maintains_safety_stock", impact.maintains_safety_stock),
             keys.k2_maintains_safety_stock)
        emit(layout.candidate(cid, "ranking_key_values", "k3_total_unmet"),
             impact_read(REC_RANK_03, "total_unmet_demand", impact.total_unmet_demand), keys.k3_total_unmet)
        if cid in options:
            option = options[cid]
            arrival_read = Inputs(REC_RANK_04).field(option, "arrival_day")
            cost_read = Inputs(REC_RANK_05).field(option, "cost")
            id_read = Inputs(REC_RANK_06).field(option, "option_id")
        else:
            estimate = estimates[cid]
            assert estimate.cost is not None
            arrival_read = Inputs(REC_RANK_04).add(
                traced_input(estimate.arrival_day, layout.alternative(cid, "arrival_day"), REC_RANK_04))
            cost_read = Inputs(REC_RANK_05).add(
                traced_input(estimate.cost.total, layout.alternative(cid, "cost", "total"), REC_RANK_05))
            id_read = Inputs(REC_RANK_06).field(profiles[cid], "profile_id")
        emit(layout.candidate(cid, "ranking_key_values", "k4_arrival_day"), arrival_read, keys.k4_arrival_day)
        emit(layout.candidate(cid, "ranking_key_values", "k5_cost"), read(cost_read, layout.comparability()),
             "unknown" if keys.k5_cost is None else keys.k5_cost)
        emit(layout.candidate(cid, "ranking_key_values", "k6_candidate_id"), id_read, keys.k6_candidate_id)

    ranked_ids = [r.evaluation.candidate_id for r in candidates if r.ranking_keys is not None]
    order = [r.evaluation.candidate_id for r in sorted((r for r in candidates if r.rank is not None),
                                                       key=lambda r: r.rank or 0)]
    for ranked in candidates:
        cid = ranked.evaluation.candidate_id
        inputs = Inputs(REC_RANK_07)
        if ranked.rank is not None:
            for other in ranked_ids:
                for key, _ in KEY_RULES:
                    read(inputs, layout.candidate(other, "ranking_key_values", key))
            emit(layout.candidate(cid, "rank"), inputs, ranked.rank, ranked=True, order=order)
        else:
            inputs.extend(cause(cid, REC_RANK_07))
            emit(layout.candidate(cid, "rank"), inputs, None, ranked=False,
                 not_ranked_reason=ranked.evaluation.not_ranked_reason)
    return drafts
