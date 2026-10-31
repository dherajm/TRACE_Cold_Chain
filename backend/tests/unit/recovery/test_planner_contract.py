"""Recovery Planner contract path for transport candidates (contracts §6.3 to §6.5, §8.3; REC-RANK-01 to 07).

The TTCE and the Planner run through their contract paths into one trace, as the
analyzer will compose them. TF-1 destination inventory: opening 6,000, demand
500 per day, safety stock 1,000. Ranks and unmet demand must equal the kernel's.
"""

import copy
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError

from app.engines.ttce.boundary import run_ttce_request, ttce_input_sources, ttce_result
from app.engines.ttce.inputs import _TtceRequest
from app.engines.ttce.trace import ttce_trace_drafts
from app.models.common import Basis, CandidateKind, Source, parse_json_pointer
from app.models.inventory import ClockReceipt
from app.models.output_layout import alternative, candidate, candidate_impact, get_at
from app.models.provenance import InputRef, InputValue, TracedValue
from app.models.recovery import CandidateEvaluation, PlannerRequest, PlannerResult
from app.models.traces import echo_from
from app.models.ttce_request import TtceRequest
from app.recovery.boundary import planner_input_sources, planner_result, run_planner_request
from app.recovery.planner import _PlannerResult
from app.recovery.trace import planner_trace_drafts
from app.traces.builder import Trace, build_trace
from app.traces.positions import validate_run_trace
from tests.regression.test_tf1_variants import _variant
from tests.regression.tf1_network import tf1_v1_request
from tests.unit.engines.ttce.contract_builders import REGISTRY, lift

TP, RP = "/analyzer_output/transport_estimates", "/analyzer_output/recovery"
VARIANTS = ("V1", "V2", "V3", "V4", "V5", "V8", "V9", "V10", "V11", "V12", "V13")
RANKS = {
    "V1": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5},
    "V2": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-SUEZ": 4, "ALT-CAPE": 5},
    "V3": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5},
    "V4": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": None},
    "V5": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5},
    "V8": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5},
    "V9": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5},
    "V10": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-SUEZ": 4, "ALT-CAPE": 5},
    "V11": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5},
    "V12": {"ALT-AIR": None, "ALT-SEAAIR": 1, "ALT-RAIL": 2, "ALT-CAPE": 3, "ALT-SUEZ": 4},
    "V13": {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5},
}


def iv(value: int, ref_id: str, path: str | None = None, source: Source = Source.USER_INPUT) -> "InputValue[Any]":
    basis = "simulated" if source == Source.SIMULATED else "user_provided"
    return InputValue(value=value, basis=basis, source=source, ref=InputRef(kind="fact", id=ref_id, path=path),
                      supporting_inputs=[], assumption_kind=None, rationale=None, evidence_ids=[])


class Run:
    """TTCE and Planner through their contract paths, into one trace."""

    def __init__(self, ttce: TtceRequest, receipts: tuple[tuple[int, int], ...] = (),
                 inventory: tuple[int, int, int] = (6000, 500, 1000), inventory_source: Source = Source.USER_INPUT,
                 baseline: "TracedValue[Any] | None" = None) -> None:
        self.ttce_request = ttce
        kernel = run_ttce_request(ttce)
        drafts = ttce_trace_drafts(ttce, kernel, prefix=TP)
        sources = ttce_input_sources(ttce)
        first = build_trace(drafts, rule_versions=REGISTRY, input_sources=sources)
        self.ttce = ttce_result(ttce, kernel, first.by_output_ref, prefix=TP)
        current = [e for e in self.ttce.alternatives.values() if e.is_current_plan]
        opening, demand, safety = inventory
        self.request = PlannerRequest(
            baseline_arrival=baseline if baseline is not None else current[0].arrival_day,
            opening_inventory=iv(opening, "f-opening", source=inventory_source),
            daily_demand=iv(demand, "f-demand", source=inventory_source),
            safety_stock=iv(safety, "f-safety", source=inventory_source),
            scheduled_receipts=[ClockReceipt(day=iv(d, f"f-receipt-{i}", "/day", inventory_source),
                                             quantity=iv(q, f"f-receipt-{i}", "/quantity", inventory_source))
                                for i, (d, q) in enumerate(receipts)],
            transport_estimates=list(self.ttce.alternatives.values()),
            supply_option_list=iv([], "f-supply_options", source=inventory_source), supply_options=[])
        self.kernel: _PlannerResult = run_planner_request(self.request)
        self.sources = {**sources, **planner_input_sources(self.request)}
        planner = planner_trace_drafts(self.request, self.kernel, {p.profile_id: p for p in ttce.route_profiles},
                                       prefix=RP, ttce_prefix=TP)
        self.trace: Trace = build_trace(drafts + planner, rule_versions=REGISTRY, input_sources=self.sources)
        self.result = planner_result(self.request, self.kernel, self.trace.by_output_ref, self.sources, prefix=RP,
                                     ttce_prefix=TP)

    def document(self) -> dict[str, Any]:
        return {"analyzer_output": {"transport_estimates": self.ttce.model_dump(mode="json"),
                                    "recovery": self.result.model_dump(mode="json")}}


def run(name: str, **options: Any) -> Run:
    return Run(lift(_variant(name), options.pop("sources", None)), **options)


def raw_refs(trace: Trace, pointer: str) -> set[tuple[str, str, str | None]]:
    found: set[tuple[str, str, str | None]] = set()
    for item in trace.entry(pointer).inputs:
        if item.ref.kind == "run_output":
            found |= raw_refs(trace, item.ref.path or "")
        else:
            found.add((item.ref.kind, item.ref.id, item.ref.path))
    return found


def direct_paths(trace: Trace, pointer: str) -> set[str | None]:
    return {item.ref.path for item in trace.entry(pointer).inputs if item.ref.kind == "run_output"}


# --- Golden values through the contract path ---------------------------------------------------------------


@pytest.mark.parametrize("name", VARIANTS)
def test_ranks_equal_the_tf1_golden_ranks(name: str) -> None:
    assert {cid: c.rank for cid, c in run(name).result.candidates.items()} == RANKS[name]


@pytest.mark.parametrize(("name", "cid", "unmet"), [("V2", "ALT-SUEZ", 10500), ("V3", "ALT-SUEZ", 20500),
                                                     ("V8", "ALT-CAPE", 13500), ("V8", "ALT-SUEZ", 14000),
                                                     ("V10", "ALT-SUEZ", 7000), ("V11", "ALT-RAIL", 4500)])
def test_unmet_demand_golden_values(name: str, cid: str, unmet: int) -> None:
    assert run(name).result.candidates[cid].resulting_total_unmet_demand.value == unmet


@pytest.mark.parametrize("name", VARIANTS)
def test_every_value_is_the_kernels(name: str) -> None:
    r = run(name)
    for ranked in r.kernel.candidates:
        e, c = ranked.evaluation, r.result.candidates[ranked.evaluation.candidate_id]
        assert (c.evaluable, c.rank, c.prevents_stockout, c.maintains_safety_stock, c.not_ranked_reason) == (
            e.evaluable, ranked.rank, e.prevents_stockout, e.maintains_safety_stock, e.not_ranked_reason)
        assert (c.arrival_day.value, c.resulting_total_unmet_demand.value, c.resulting_stockout_day.value) == (
            e.arrival_day, e.resulting_total_unmet_demand, e.resulting_stockout_day)
    costs = r.kernel.cost_comparability
    assert (r.result.cost_comparability.comparable, r.result.cost_comparability.currencies) == (
        costs.comparable, list(costs.currencies))


@pytest.mark.parametrize("name", VARIANTS)
def test_outputs_and_trace_agree(name: str) -> None:
    r = run(name)
    assert validate_run_trace(r.document(), r.trace) == []


def test_rec_rules_carry_the_planner_version() -> None:
    entries = [e for e in run("V1").trace.entries if e.rule_id.startswith("REC-")]
    assert {e.rule_id for e in entries} == {f"REC-RANK-0{n}" for n in range(1, 8)}
    assert {e.rule_version for e in entries} == {"recovery-planner-v1"}


# --- Aliases and the candidate's Clock --------------------------------------------------------------------------


def test_evaluable_values_repeat_the_ttce_and_clock_values_exactly() -> None:
    r = run("V1")
    air, estimate = r.result.candidates["ALT-AIR"], r.ttce.alternatives["ALT-AIR"]
    assert air.arrival_day == estimate.arrival_day and estimate.cost is not None and air.cost == estimate.cost.total
    impact = air.inventory_impact
    assert impact.stockout_day.trace_id == r.trace.entry(candidate_impact("ALT-AIR", "stockout_day")).trace_id  # type: ignore[union-attr]
    assert air.resulting_stockout_day == impact.stockout_day  # type: ignore[union-attr]


def test_candidate_clock_uses_the_alternatives_arrival_as_a() -> None:
    r = run("V1")
    projection = r.trace.entry(candidate_impact("ALT-SUEZ", "projection"))
    assert alternative("ALT-SUEZ", "arrival_day") in direct_paths(r.trace, projection.output_ref)
    assert r.result.candidates["ALT-SUEZ"].inventory_impact.horizon.last_day == 37  # type: ignore[union-attr]


# --- Ranking keys and ranks (R-1) ---------------------------------------------------------------------------------


def test_each_key_reads_what_it_orders_by() -> None:
    r = run("V1")
    key = lambda name: candidate("ALT-RAIL", "ranking_key_values", name)  # noqa: E731
    assert direct_paths(r.trace, key("k1_prevents_stockout")) == {candidate_impact("ALT-RAIL", "prevents_stockout")}
    assert direct_paths(r.trace, key("k3_total_unmet")) == {candidate_impact("ALT-RAIL", "total_unmet_demand")}
    assert direct_paths(r.trace, key("k4_arrival_day")) == {alternative("ALT-RAIL", "arrival_day")}
    assert direct_paths(r.trace, key("k5_cost")) == {alternative("ALT-RAIL", "cost", "total"),
                                                     "/analyzer_output/recovery/cost_comparability"}
    assert {i.ref.path for i in r.trace.entry(key("k6_candidate_id")).inputs} == {"/profile_id"}


def test_a_ranked_rank_reads_every_ranked_candidates_keys() -> None:
    r = run("V4")
    paths = direct_paths(r.trace, candidate("ALT-AIR", "rank"))
    assert len(paths) == 4 * 6 and not any("ALT-SUEZ" in (p or "") for p in paths)  # four ranked candidates
    assert r.trace.entry(candidate("ALT-AIR", "rank")).intermediate_values["order"] == [
        "ALT-AIR", "ALT-SEAAIR", "ALT-RAIL", "ALT-CAPE"]


def test_an_unranked_rank_reads_only_its_cause() -> None:
    r = run("V4")
    entry = r.trace.entry(candidate("ALT-SUEZ", "rank"))
    assert direct_paths(r.trace, entry.output_ref) == {alternative("ALT-SUEZ", "arrival_day")}
    assert entry.intermediate_values["ranked"] is False
    assert r.result.candidates["ALT-SUEZ"].rank is None


# --- Candidates that cannot be evaluated (T-4b) -------------------------------------------------------------------


def test_unknown_transit_candidate_has_unknown_placeholders_naming_its_arrival() -> None:
    suez = run("V4").result.candidates["ALT-SUEZ"]
    assert (suez.evaluable, suez.ranking_key_values, suez.prevents_stockout) == (False, None, None)
    for value in (suez.resulting_breach_day, suez.resulting_stockout_day, suez.resulting_total_unmet_demand):
        assert (value.basis, value.trace_id) == ("unknown", None)
        assert [i.ref.path for i in value.supporting_inputs] == [alternative("ALT-SUEZ", "arrival_day")]
    assert suez.arrival_day.basis == "unknown" and suez.arrival_day.trace_id is not None  # alias of the unknown TT-09
    assert suez.cost.value is not None and suez.cost.value.amount_minor == 450000  # cost is still known
    assert suez.inventory_impact.status == "unknown"  # type: ignore[union-attr]


def test_excluded_candidate_values_are_not_applicable_and_caused_by_the_mode_selection() -> None:
    air = run("V12", sources={"f-mode_selection": Source.USER_INPUT}).result.candidates["ALT-AIR"]
    for value in (air.arrival_day, air.cost, air.resulting_breach_day, air.resulting_total_unmet_demand):
        assert value.null_meaning == "not_applicable" and value.trace_id is None
    assert {i.ref.id for i in air.cost.supporting_inputs} == {"f-mode_selection", "ALT-AIR"}


def test_v14_no_candidates_has_null_cost_comparability_and_no_trace() -> None:
    # V14: no route profiles, a direct arrival on Day 30, and no supply options (D4: nothing is ranked).
    request = lift(replace(tf1_v1_request(), destination_node="DEST-2", route_profiles=(), current_plan_profile_id=None))
    direct = echo_from(InputRef(kind="fact", id="f-new_arrival_day", path=None), value=30, unit="day",
                       basis=Basis.USER_PROVIDED, source=Source.USER_INPUT)
    run = Run(request, baseline=direct)
    assert (run.result.status, run.result.candidates, run.result.cost_comparability) == ("no_candidates", {}, None)
    assert not any(e.output_ref.startswith(RP) for e in run.trace.entries)
    assert validate_run_trace(run.document(), run.trace) == []


# --- Cost comparability (REC-RANK-05, spec §9.4) -------------------------------------------------------------------


def usd(request: _TtceRequest, profile_id: str) -> _TtceRequest:
    def convert(profile: Any) -> Any:
        if profile.profile_id != profile_id:
            return profile
        legs = tuple(replace(leg, cost_items=tuple(replace(i, currency="USD") for i in leg.cost_items)) for leg in profile.legs)
        return replace(profile, currency="USD", legs=legs)
    return replace(request, route_profiles=tuple(convert(p) for p in request.route_profiles))


def test_mixed_currencies_make_every_cost_key_unknown() -> None:
    r = Run(lift(usd(tf1_v1_request(), "ALT-RAIL")))
    costs = r.result.cost_comparability
    assert (costs.comparable, costs.currencies) == (False, ["EUR", "USD"])
    assert {c.ranking_key_values.k5_cost for c in r.result.candidates.values()} == {"unknown"}  # type: ignore[union-attr]
    reads = direct_paths(r.trace, "/analyzer_output/recovery/cost_comparability")
    assert alternative("ALT-RAIL", "cost", "total") in reads and alternative("ALT-AIR", "arrival_day") in reads


# --- Sources ------------------------------------------------------------------------------------------------------


def test_user_inventory_with_simulated_network_is_simulated_where_both_meet() -> None:
    r = run("V1")
    air = r.result.candidates["ALT-AIR"]
    assert r.trace.entry(candidate_impact("ALT-AIR", "days_of_cover")).source == Source.USER_INPUT  # inventory only
    assert air.resulting_stockout_day.source == Source.SIMULATED  # the projection reads the simulated arrival
    assert r.trace.entry(candidate("ALT-AIR", "ranking_key_values", "k6_candidate_id")).source == Source.SIMULATED
    assert air.source == Source.SIMULATED


def test_all_user_inputs_stay_user_input() -> None:
    every = {name: Source.USER_INPUT for name in ("f-ready_day", "f-current_node", "f-destination_node", "f-current_plan",
                                                  "f-mode_selection", "f-excluded_profiles", "f-shipment",
                                                  "DIS-RED-SEA", "ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR",
                                                  "ALT-SUEZ")}
    every |= {e.element_id: Source.USER_INPUT for e in lift(_variant("V1")).nodes + lift(_variant("V1")).segments}
    r = run("V1", sources=every)
    assert {e.source for e in r.trace.entries} == {Source.USER_INPUT}
    assert {c.source for c in r.result.candidates.values()} == {Source.USER_INPUT}


@pytest.mark.parametrize("name", ["V1", "V4"])
def test_inputs_an_output_does_not_list_never_change_it(name: str) -> None:
    # Exclusion sensitivity (spec §15.3), over the Planner's inventory inputs and scheduled receipts.
    base = Run(lift(_variant(name)), receipts=((3, 400),))
    document = base.document()
    for field, change in (("opening", (6001, 500, 1000)), ("demand", (6000, 501, 1000)), ("safety", (6000, 500, 1001))):
        other = Run(lift(_variant(name)), receipts=((3, 400),), inventory=change).document()
        ref = ("fact", {"opening": "f-opening", "demand": "f-demand", "safety": "f-safety"}[field], None)
        for entry in base.trace.entries:
            if ref not in raw_refs(base.trace, entry.output_ref):
                tokens = parse_json_pointer(entry.output_ref)
                assert comparable(get_at(other, tokens)) == comparable(get_at(document, tokens)), (entry.output_ref, ref)


def comparable(value: Any) -> Any:
    return value.get("value") if isinstance(value, dict) and "trace_id" in value else value


# --- Models -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [
    lambda d: d["candidates"]["ALT-AIR"].update(rank=2),
    lambda d: d["candidates"]["ALT-AIR"].update(prevents_stockout=False),
    lambda d: d["candidates"]["ALT-AIR"]["ranking_key_values"].update(k4_arrival_day=6),
    lambda d: d["candidates"]["ALT-AIR"].update(candidate_kind="supply_option"),
    lambda d: d["candidates"]["ALT-AIR"].update(rank=None),
    lambda d: d["cost_comparability"].update(note="costs differ"),
    lambda d: d.update(status="no_candidates"),
    lambda d: d["candidates"].update({"ALT-X": d["candidates"].pop("ALT-AIR")}),
])
def test_inconsistent_results_are_rejected(change: Any) -> None:
    data = copy.deepcopy(run("V1").result.model_dump(mode="json"))
    change(data)
    with pytest.raises(ValidationError):
        PlannerResult.model_validate(data)


def test_a_candidates_kind_matches_its_source_ref() -> None:
    # D1 lifted SUP-1: supply options are candidates, referenced by option ID (P-26).
    data = run("V1").result.candidates["ALT-AIR"].model_dump(mode="json")
    with pytest.raises(ValidationError, match="option ID"):
        CandidateEvaluation.model_validate({**data, "candidate_kind": CandidateKind.SUPPLY_OPTION})
    with pytest.raises(ValidationError, match="option ID"):
        CandidateEvaluation.model_validate({**data, "candidate_kind": CandidateKind.SUPPLY_OPTION,
                                            "source_ref": {"option_id": "OTHER"}})
    with pytest.raises(ValidationError, match="current plan"):
        CandidateEvaluation.model_validate({**data, "candidate_kind": CandidateKind.SUPPLY_OPTION,
                                            "source_ref": {"option_id": "ALT-AIR"}, "is_current_plan": True})


def test_result_round_trips_and_is_frozen() -> None:
    result = run("V4").result
    assert PlannerResult.model_validate_json(result.model_dump_json()) == result
    with pytest.raises(ValidationError):
        result.status = "no_candidates"  # type: ignore[misc]


def test_unknown_inventory_is_rejected() -> None:
    data = run("V1").request.model_dump(mode="json")
    data["opening_inventory"]["value"] = "unknown"
    with pytest.raises(ValidationError):
        PlannerRequest.model_validate(data)
