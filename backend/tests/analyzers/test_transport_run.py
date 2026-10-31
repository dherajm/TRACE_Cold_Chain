"""The `transport_disruption` run composition and typed run outputs (contracts §3.6, §8.3; M8 batch 8A).

TF-1 runs go through the production `run_transport`; the test `Pipeline` plays
the orchestrator (rule registry, trace builder, compliance, recommendation).
Restrictions stay in force: no transport candidates blocks the Planner's
outputs (D-E2), and arrival conflicts are refused, never resolved here.
"""

from functools import cache
from typing import Any

import pytest
from pydantic import ValidationError

from app.analyzers.transport_disruption.run import TransportRunError, TransportRunInputs, run_transport
from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.engines.ttce.rules import TTCE_RULE_TABLES
from app.interpreter.rules import DERIVATION_RULE_TABLE
from app.interpreter.trace import derivation_input_sources, derivation_trace_drafts, derived_inputs
from app.models.common import Basis, Source
from app.models.inventory import InventoryImpact, UnknownInventoryImpact
from app.models.output_layout import DERIVED_INPUTS, alternative, derived_input
from app.models.provenance import InputRef, InputValue
from app.models.run_outputs import NO_ROUTE_PLAN_NOTE, AnalyzerRunOutput, RulePackSelection, RunOutputs
from app.models.traces import trace_id_for
from app.recovery.rules import RECOVERY_RULE_TABLE
from app.traces.builder import build_trace
from app.traces.positions import validate_run_trace
from app.traces.registry import compose_rule_versions
from tests.regression.test_tf1_variants import _variant
from tests.unit.compliance.contract_builders import RULE_PACK, Pipeline, _fact
from tests.unit.engines.ttce.contract_builders import lift
from tests.unit.interpreter.derived_builders import derived_facts, named
from tests.unit.traces.test_registry import versions

VARIANTS = ("V1", "V2", "V3", "V4", "V5", "V8", "V9", "V10", "V11", "V12", "V13")
PACK = {"rule_pack_id": RULE_PACK.rule_pack_id, "rule_pack_version": RULE_PACK.rule_pack_version}
VERSIONS = versions(rule_packs=[{**PACK, "rule_set_version": RULE_PACK.rule_set_version}])
REGISTRY = compose_rule_versions((*TTCE_RULE_TABLES, CLOCK_RULE_TABLE, RECOVERY_RULE_TABLE, DERIVATION_RULE_TABLE),
                                 versions=VERSIONS)


@cache
def pipeline(name: str) -> Pipeline:
    return Pipeline(_variant(name))


def build(drafts: Any, sources: Any) -> Any:
    return build_trace(drafts, rule_versions=REGISTRY, input_sources=sources).by_output_ref


def inputs(**changes: Any) -> TransportRunInputs:
    values: dict[str, Any] = {
        "transport": lift(_variant("V1"), {}), "direct_arrival": None, "opening_inventory": _fact(6000, "f-opening"),
        "daily_demand": _fact(500, "f-demand"), "safety_stock": _fact(1000, "f-safety"), "scheduled_receipts": [],
        "supply_option_list": _fact([], "f-supply_options"), "supply_options": [],
        "rule_pack_selection": [RulePackSelection(**PACK)], "versions": VERSIONS}
    return TransportRunInputs(**{**values, **changes})


# --- TF-1 runs through the production composition ---------------------------------------------------------------------


@pytest.mark.parametrize("name", VARIANTS)
def test_every_tf1_run_has_complete_trace_coverage(name: str) -> None:
    p = pipeline(name)
    assert validate_run_trace(p.document(), p.trace) == []
    assert RunOutputs.model_validate_json(p.outputs.model_dump_json()) == p.outputs


def test_tf1_v1_run_outputs() -> None:
    p = pipeline("V1")
    output = p.outputs.analyzer_output
    assert output.transport_section_note is None and output.transport_estimates is not None
    assert output.baseline_arrival.value == 38
    assert output.baseline_arrival.trace_id == trace_id_for(alternative("ALT-SUEZ", "arrival_day"))  # an alias
    assert isinstance(output.baseline_impact, InventoryImpact)
    assert (output.baseline_impact.stockout_day.value, output.baseline_impact.total_unmet_demand.value) == (13, 12500)
    ranks = {cid: c.rank for cid, c in output.recovery.candidates.items()}
    assert ranks == {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}
    cost = output.transport_estimates.alternatives["ALT-AIR"].cost
    assert cost is not None and cost.total.model_dump(mode="json")["value"] == {"amount_minor": 1367500, "currency": "EUR"}
    assert p.outputs.recommended_candidate_id == "ALT-AIR"
    assert [r.model_dump() for r in output.rule_pack_selection] == [PACK] and output.versions == VERSIONS


def test_an_unknown_current_plan_arrival_gives_an_unknown_impact_naming_its_cause() -> None:
    output = pipeline("V4").outputs.analyzer_output
    assert output.baseline_arrival.basis == Basis.UNKNOWN
    assert isinstance(output.baseline_impact, UnknownInventoryImpact)
    assert output.baseline_impact.supporting_inputs and "unknown" in output.baseline_impact.reason


def test_runs_are_deterministic() -> None:
    first, again = pipeline("V2"), Pipeline(_variant("V2"))
    assert again.document() == first.document() and again.trace.entries == first.trace.entries


def test_the_analyzer_returns_only_its_own_drafts_and_sources() -> None:
    facts = derived_facts(30, 8, opening_inventory=6000, daily_demand=500, safety_stock=1000)
    prior = derivation_trace_drafts(facts, prefix=DERIVED_INPUTS)
    run = run_transport(inputs(), prior=prior, prior_sources=derivation_input_sources(facts), build=build)
    assert not {d.output_ref for d in run.drafts} & {d.output_ref for d in prior}
    assert not set(run.input_sources) & set(derivation_input_sources(facts))
    assert run.drafts[0].output_ref.startswith("/analyzer_output/transport_estimates/")


# --- Arrival sources and the restrictions kept -------------------------------------------------------------------------


def direct(value: Any, *, basis: Basis = Basis.USER_PROVIDED, ref: InputRef | None = None, **extra: Any) -> "InputValue[Any]":
    return InputValue(value=value, basis=basis, source=Source.USER_INPUT, ref=ref or InputRef(kind="fact", id="f-arrival", path=None),
                      supporting_inputs=extra.get("supporting_inputs", []), assumption_kind=None, rationale=None,
                      evidence_ids=[])


def test_a_direct_arrival_with_a_current_route_plan_is_a_conflict_not_a_choice() -> None:
    with pytest.raises(TransportRunError, match="FR-SEN-11"):
        run_transport(inputs(direct_arrival=direct(38)), prior=[], prior_sources={}, build=build)


def test_no_current_plan_and_no_direct_arrival_is_refused() -> None:
    no_plan = inputs().transport.model_copy(update={"current_plan_profile_id": None})  # type: ignore[union-attr]
    with pytest.raises(TransportRunError, match="no source"):
        run_transport(inputs(transport=no_plan), prior=[], prior_sources={}, build=build)


@pytest.mark.parametrize("arrival", ["direct", "derived", "unknown"])
def test_d4_without_a_route_plan_or_options_the_result_is_no_candidates(arrival: str) -> None:
    facts = derived_facts(9, 6)  # AC-19 inputs: opening 3,000, demand 250, safety stock 500
    prior, sources = derivation_trace_drafts(facts, prefix=DERIVED_INPUTS), derivation_input_sources(facts)
    if arrival == "derived":
        value = derived_inputs(facts, build(prior, sources), prefix=DERIVED_INPUTS)["new_arrival_day"]
        given = direct(15, basis=Basis.DERIVED, ref=InputRef(kind="run_output", id=trace_id_for(derived_input("new_arrival_day")),
                                                              path=derived_input("new_arrival_day")),
                       supporting_inputs=value.supporting_inputs)
    else:
        given = direct(15 if arrival == "direct" else "unknown")
    run = inputs(transport=None, direct_arrival=given, opening_inventory=_fact(3000, "f-opening"),
                 daily_demand=_fact(250, "f-demand"), safety_stock=_fact(500, "f-safety"))
    result = run_transport(run, prior=prior, prior_sources={**sources, ("fact", "f-arrival"): Source.USER_INPUT},
                           build=build)
    recovery = result.output.recovery
    assert (recovery.status, recovery.candidates, recovery.cost_comparability) == ("no_candidates", {}, None)
    assert not any(d.output_ref.startswith("/analyzer_output/recovery") for d in result.drafts)  # D4: nothing ranked
    assert result.output.transport_section_note == "Not available: no route plan in this scenario"
    impact = result.output.baseline_impact
    if arrival == "unknown":
        assert impact.status == "unknown"  # type: ignore[union-attr]
    else:  # AC-19 golden values (A = 15)
        assert (impact.days_of_cover.value, impact.breach_day.value, impact.stockout_day.value,  # type: ignore[union-attr]
                impact.uncovered_days.value, impact.total_unmet_demand.value) == (12, 11, 13, 2, 500)  # type: ignore[union-attr]


def test_a_derived_arrival_read_by_its_fact_id_is_refused() -> None:
    facts = derived_facts(9, 6)
    arrival = named(facts, "new_arrival_day")
    given = direct(15, basis=Basis.DERIVED, ref=InputRef(kind="fact", id=arrival.fact_id, path=None),
                   supporting_inputs=arrival.supporting_inputs)
    with pytest.raises(TransportRunError, match="SEN-DER-01"):
        run_transport(inputs(transport=None, direct_arrival=given), prior=[], prior_sources={}, build=build)


# --- Run-output models -------------------------------------------------------------------------------------------------


def analyzer_json(**changes: Any) -> dict[str, Any]:
    return {**pipeline("V1").outputs.analyzer_output.model_dump(mode="json"), **changes}


def test_the_transport_note_is_given_exactly_without_transport_estimates() -> None:
    with pytest.raises(ValidationError, match="FR-TRN-09"):
        AnalyzerRunOutput.model_validate(analyzer_json(transport_section_note=NO_ROUTE_PLAN_NOTE))
    with pytest.raises(ValidationError, match="FR-TRN-09"):
        AnalyzerRunOutput.model_validate(analyzer_json(transport_estimates=None))


def test_exactly_one_rule_pack_recorded_in_the_versions() -> None:
    with pytest.raises(ValidationError, match="REG-1"):
        AnalyzerRunOutput.model_validate(analyzer_json(rule_pack_selection=[PACK, {**PACK, "rule_pack_id": "other"}]))
    with pytest.raises(ValidationError, match="C-09"):
        AnalyzerRunOutput.model_validate(analyzer_json(rule_pack_selection=[{**PACK, "rule_pack_version": "v9"}]))


def outputs_json(**changes: Any) -> dict[str, Any]:
    return {**pipeline("V5").outputs.model_dump(mode="json"), **changes}


def test_run_outputs_hold_one_compliance_result_per_candidate_from_the_selected_pack() -> None:
    data = outputs_json()
    data["compliance_results"].pop("ALT-AIR")
    with pytest.raises(ValidationError, match="FR-GDP-02"):
        RunOutputs.model_validate(data)
    data = outputs_json()
    data["compliance_results"]["ALT-AIR"]["candidate_id"] = "ALT-RAIL"
    with pytest.raises(ValidationError, match="keyed by another"):
        RunOutputs.model_validate(data)
    data = outputs_json()
    data["compliance_results"]["ALT-AIR"]["rule_pack_version"] = "v1"
    with pytest.raises(ValidationError, match="selected rule pack"):
        RunOutputs.model_validate(data)


def test_the_recommendation_is_a_candidate_or_null() -> None:
    with pytest.raises(ValidationError, match="one of the run's candidates"):
        RunOutputs.model_validate(outputs_json(recommended_candidate_id="ALT-ROAD"))
    assert RunOutputs.model_validate(outputs_json(recommended_candidate_id=None)).recommended_candidate_id is None
