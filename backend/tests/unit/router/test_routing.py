"""Analyzer Router (spec §6.5; FR-RTE-01 to FR-RTE-09; contracts §3.5, §3.7; EC-RTE-01 to EC-RTE-07; AC-21, AC-22, AC-24 routing parts)."""

import itertools

import pytest

from app.analyzers.base import _schema_ref
from app.analyzers.transport_disruption.analyzer import TransportDisruptionAnalyzer
from app.interpreter.answers import _Answer, _TypeConfirmation
from app.models.common import CoverageResult, DecisionState, ScenarioType
from app.models.routing import CoverageAssessment
from app.models.scenario import _Scenario
from app.router.registry import RegistryInvalid, _AnalyzerRegistry, _build_production_registry
from app.router.routing import ANALYZER_FAILED, COVERAGE_STATEMENT, AnalyzerFailed, _route, _RoutingDecision
from tests.analyzers.stub import StubAnalyzer
from tests.unit.interpreter.builders import (
    adapter_fact,
    answer,
    conflict_question,
    context,
    fact,
    id_generator,
    interpret,
    proposed,
    raw,
    scenario_of,
    without,
)

PRODUCTION = _build_production_registry()
RED_SEA = {"scenario_id": "scn-1", "description": "Red Sea disruption is forcing reroutes on our cold-chain lane."}


def route(scenario: _Scenario, registry: _AnalyzerRegistry = PRODUCTION) -> _RoutingDecision:
    return _route(scenario, registry, id_generator("r"))


def confirmed(type_: str, subtype: str | None = None) -> _Scenario:
    s = scenario_of(interpret(RED_SEA))
    return scenario_of(answer(s, type_confirmation=_TypeConfirmation(type_, subtype)))


# --- Registry (FR-RTE-01, AC-24) ------------------------------------------------------------------------


def test_production_registry_holds_only_transport_disruption() -> None:
    assert [a.analyzer_id for a in PRODUCTION.analyzers] == ["transport_disruption"]
    assert not any(isinstance(a, StubAnalyzer) for a in PRODUCTION.analyzers)


def test_duplicate_analyzer_ids_are_refused() -> None:
    with pytest.raises(RegistryInvalid):
        _AnalyzerRegistry([StubAnalyzer(), StubAnalyzer()])


# --- Routing rules (spec §6.5) ---------------------------------------------------------------------------


def test_complete_transport_scenario_is_routed_and_detected() -> None:
    decision = route(scenario_of(interpret()))
    assert (decision.outcome, decision.target_state, decision.selected_analyzer) == (
        "routed", DecisionState.DETECTED, ("transport_disruption", "transport_disruption-v1"),
    )
    assert [a.analyzer_id for a in decision.assessments] == ["transport_disruption"]
    assert decision.coverage_report is None


def test_ec_rte_03_unconfirmed_suggestion_runs_no_analyzer() -> None:
    decision = route(scenario_of(interpret(RED_SEA)))
    assert (decision.outcome, decision.target_state, decision.assessments) == ("needs_clarification", DecisionState.NEEDS_CLARIFICATION, ())


def test_ac22_free_text_red_sea_needs_clarification_with_a_question_per_missing_input() -> None:
    s = confirmed("transport_disruption", "route_disruption")
    decision = route(s)
    assert (decision.outcome, decision.target_state) == ("needs_clarification", DecisionState.NEEDS_CLARIFICATION)
    assert s.facts == ()  # no delay, arrival, or network element was created
    asked = {q.target_ref for q in s.clarification_questions}
    assert asked == {m.input_name for m in s.missing_inputs} == {
        "product_id", "regulatory_profile", "affected_shipment_id", "opening_inventory", "daily_demand",
        "safety_stock", "scheduled_receipts", "current_plan_arrival",
    }


def test_ec_rte_06_unconfirmed_proposal_counts_as_missing() -> None:
    s = scenario_of(interpret(raw(structured_facts=without("safety_stock"))))
    s = scenario_of(answer(proposed(s, "safety_stock", 500, "inventory_units")))
    assert [m.reason for m in s.missing_inputs] == ["unconfirmed_proposal"]
    assert route(s).outcome == "needs_clarification"


def test_ec_rte_01_ac21_tariff_change_has_no_coverage() -> None:
    s = confirmed("tariff_change")
    decision = route(s)
    assert (decision.outcome, decision.target_state, decision.selected_analyzer) == (
        "coverage_unavailable", DecisionState.COVERAGE_UNAVAILABLE, None,
    )
    report = decision.coverage_report
    assert report is not None
    assert report.statement == COVERAGE_STATEMENT == (
        "TRACE has no analytical coverage for this scenario and has not produced a recommendation."
    )
    assert report.scenario_type == ScenarioType.TARIFF_CHANGE
    assert report.registered_analyzers == (("transport_disruption", (ScenarioType.TRANSPORT_DISRUPTION,)),)
    assert report.reason == "no registered analyzer handles tariff_change"
    assert report.missing_inputs_or_capabilities == ("an analyzer for tariff_change",)
    assert report.user_options == ("provide_more_information", "reclassify", "withdraw")
    assert [a.result for a in decision.assessments] == [CoverageResult.NOT_APPLICABLE]  # every analyzer was asked


def test_ec_rte_02_type_other_has_no_coverage() -> None:
    decision = route(confirmed("none_of_these"))
    assert decision.outcome == "coverage_unavailable" and decision.assessments == ()
    assert decision.coverage_report is not None and "other" in decision.coverage_report.reason


def test_ec_rte_07_unsupported_regulatory_profile_has_no_coverage() -> None:
    s = scenario_of(interpret(raw(structured_facts={**without("regulatory_profile"), **fact("regulatory_profile", "hazmat")})))
    decision = route(s)
    assert decision.outcome == "coverage_unavailable"
    assert decision.coverage_report is not None
    assert decision.coverage_report.reason == "no rule pack for this regulatory profile: hazmat"
    assert {f.name for f in decision.coverage_report.facts_understood} >= {"regulatory_profile", "product_id"}


def test_resolving_a_profile_conflict_with_an_unsupported_value_gives_no_coverage() -> None:
    adapter = (adapter_fact("regulatory_profile", "gdp_cold_chain"),)
    s = scenario_of(interpret(raw(structured_facts={**without("regulatory_profile"), **fact("regulatory_profile", "none_declared")}),
                              context(adapter_facts=adapter)))
    q = conflict_question(s, "regulatory_profile")
    resolved = scenario_of(answer(s, (_Answer(q.question_id, "value", "hazmat"),), ctx=context(adapter_facts=adapter, ids=id_generator("c"))))
    decision = route(resolved)
    assert decision.outcome == "coverage_unavailable"  # the user's resolution is the profile checked, not ignored
    assert decision.coverage_report is not None and decision.coverage_report.reason.endswith("hazmat")
    supported = scenario_of(answer(s, (_Answer(q.question_id, "value", "gdp_cold_chain"),), ctx=context(adapter_facts=adapter, ids=id_generator("d"))))
    assert route(supported).outcome == "routed"


# --- Several analyzers (FR-RTE-06, EC-RTE-04, AC-24) --------------------------------------------------------


def test_ec_rte_04_two_supported_analyzers_ask_the_user_to_choose() -> None:
    stub = StubAnalyzer(scenario_types=(ScenarioType.TRANSPORT_DISRUPTION,), result=CoverageResult.SUPPORTED)
    decision = route(scenario_of(interpret()), _AnalyzerRegistry([TransportDisruptionAnalyzer(), stub]))
    assert (decision.outcome, decision.target_state, decision.selected_analyzer) == ("needs_clarification", DecisionState.NEEDS_CLARIFICATION, None)
    question = decision.analyzer_choice_question
    assert question is not None and question.target == "analyzer_choice"
    assert question.options == ("stub_analyzer", "transport_disruption")


@pytest.mark.parametrize("stub_result", list(CoverageResult))
def test_registry_order_never_changes_the_outcome(stub_result: CoverageResult) -> None:
    stub = StubAnalyzer(scenario_types=(ScenarioType.TRANSPORT_DISRUPTION,), result=stub_result)
    s = scenario_of(interpret())
    outcomes = set()
    for order in itertools.permutations([TransportDisruptionAnalyzer(), stub]):
        decision = route(s, _AnalyzerRegistry(list(order)))
        outcomes.add((decision.outcome, decision.target_state, decision.selected_analyzer,
                      decision.analyzer_choice_question.options if decision.analyzer_choice_question else None))
    assert len(outcomes) == 1


def test_ac24_stub_analyzer_in_a_test_registry_is_routed_without_core_changes() -> None:
    stub = StubAnalyzer()
    registry = _AnalyzerRegistry([TransportDisruptionAnalyzer(), stub])
    ctx = context(schemas=(_schema_ref(TransportDisruptionAnalyzer()), _schema_ref(stub)))
    s = scenario_of(interpret({"scenario_id": "scn-1", "declared_type": "demand_shock",
                               "structured_facts": fact("stub_metric", 7)}, ctx))
    assert s.missing_inputs == ()
    decision = route(s, registry)
    assert (decision.outcome, decision.selected_analyzer) == ("routed", ("stub_analyzer", "stub-v1"))
    assert route(s).outcome == "coverage_unavailable"  # the production registry has no such analyzer


def test_ac24_interpreter_asks_for_the_stub_analyzers_inputs() -> None:
    stub = StubAnalyzer()
    ctx = context(schemas=(_schema_ref(TransportDisruptionAnalyzer()), _schema_ref(stub)))
    s = scenario_of(interpret({"scenario_id": "scn-1", "declared_type": "demand_shock", "description": "demand spike"}, ctx))
    assert [(m.input_name, m.analyzer_id) for m in s.missing_inputs] == [("stub_metric", "stub_analyzer")]


def test_needs_input_from_one_analyzer_and_not_applicable_from_another() -> None:
    stub = StubAnalyzer(scenario_types=(ScenarioType.TRANSPORT_DISRUPTION,), result=CoverageResult.NOT_APPLICABLE)
    s = scenario_of(interpret(raw(structured_facts=without("safety_stock"))))
    assert route(s, _AnalyzerRegistry([stub, TransportDisruptionAnalyzer()])).outcome == "needs_clarification"


def test_all_not_applicable_gives_coverage_unavailable_with_reasons() -> None:
    stub = StubAnalyzer(scenario_types=(ScenarioType.TRANSPORT_DISRUPTION,), result=CoverageResult.NOT_APPLICABLE)
    s = scenario_of(interpret(raw(structured_facts={**without("regulatory_profile"), **fact("regulatory_profile", "hazmat")})))
    decision = route(s, _AnalyzerRegistry([TransportDisruptionAnalyzer(), stub]))
    assert decision.outcome == "coverage_unavailable"
    assert decision.coverage_report is not None and "stub says not_applicable" in decision.coverage_report.reason


# --- Failures (FR-RTE-09, EC-RTE-05) -------------------------------------------------------------------------


def test_ec_rte_05_analyzer_exception_fails_closed() -> None:
    stub = StubAnalyzer(scenario_types=(ScenarioType.TRANSPORT_DISRUPTION,), fail=True)
    with pytest.raises(AnalyzerFailed) as raised:
        route(scenario_of(interpret()), _AnalyzerRegistry([TransportDisruptionAnalyzer(), stub]))
    assert raised.value.code == ANALYZER_FAILED


def test_analyzer_returning_another_analyzers_assessment_fails_closed() -> None:
    class Impostor(StubAnalyzer):
        def assess_coverage(self, scenario: _Scenario) -> CoverageAssessment:
            return TransportDisruptionAnalyzer().assess_coverage(scenario)  # carries another analyzer's ID

    with pytest.raises(AnalyzerFailed):
        route(scenario_of(interpret()), _AnalyzerRegistry([Impostor(scenario_types=(ScenarioType.TRANSPORT_DISRUPTION,))]))
