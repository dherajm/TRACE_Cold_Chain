"""Analyzer Router (spec §6.5; FR-RTE-02 to FR-RTE-09; contracts §3.5, §3.7).

Pure. The orchestrator audits every decision and applies its target state.

1. Only a declared or confirmed type is routed; otherwise no analyzer is asked.
2. Every registered analyzer is asked; registry order never changes the outcome.
3. Exactly one `supported` analyzer: routed, `DETECTED`.
4. More than one `supported`: the user chooses (an analyzer-choice question).
5. Otherwise, any `needs_input` from an analyzer of the type: `NEEDS_CLARIFICATION`.
6. Type `other`, no analyzer for the type, or all `not_applicable`:
   `COVERAGE_UNAVAILABLE` with a coverage report.
7. Never a closest-match fallback.
8. An analyzer error fails closed: `AnalyzerFailed` (`ANALYZER_FAILED`), no decision.

The decision and coverage report are private structures until C-10 is decided.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.analyzers.base import _ScenarioAnalyzer
from app.models.common import Confirmation, CoverageResult, DecisionState, ScenarioType, TypeStatus
from app.models.routing import CoverageAssessment
from app.models.scenario import _Fact, _Question, _Scenario
from app.router.registry import _AnalyzerRegistry

ANALYZER_FAILED = "ANALYZER_FAILED"
COVERAGE_STATEMENT = "TRACE has no analytical coverage for this scenario and has not produced a recommendation."
USER_OPTIONS = ("provide_more_information", "reclassify", "withdraw")


class AnalyzerFailed(RuntimeError):
    """An analyzer raised during coverage assessment; the orchestrator fails closed (FR-RTE-09)."""

    code = ANALYZER_FAILED


@dataclass(frozen=True)
class _CoverageReport:
    statement: str
    facts_understood: tuple[_Fact, ...]  # with bases
    scenario_type: ScenarioType | None
    registered_analyzers: tuple[tuple[str, tuple[ScenarioType, ...]], ...]
    reason: str
    missing_inputs_or_capabilities: tuple[str, ...]
    user_options: tuple[str, ...]


@dataclass(frozen=True)
class _RoutingDecision:
    outcome: Literal["routed", "needs_clarification", "coverage_unavailable"]
    target_state: DecisionState
    selected_analyzer: tuple[str, str] | None  # (analyzer_id, version) when routed
    assessments: tuple[CoverageAssessment, ...]  # every registered analyzer, in registry order
    analyzer_choice_question: _Question | None
    coverage_report: _CoverageReport | None
    reason: str


def _understood(scenario: _Scenario) -> tuple[_Fact, ...]:
    return tuple(f for f in scenario.active_facts() if f.confirmation == Confirmation.CONFIRMED and f.mapping_status == "mapped")


def _report(scenario: _Scenario, registry: _AnalyzerRegistry, reason: str, missing: Sequence[str]) -> _CoverageReport:
    return _CoverageReport(
        statement=COVERAGE_STATEMENT,
        facts_understood=_understood(scenario),
        scenario_type=scenario.scenario_type,
        registered_analyzers=tuple((a.analyzer_id, tuple(a.scenario_types)) for a in registry.analyzers),
        reason=reason,
        missing_inputs_or_capabilities=tuple(missing),
        user_options=USER_OPTIONS,
    )


def _unavailable(scenario: _Scenario, registry: _AnalyzerRegistry, assessments: tuple[CoverageAssessment, ...],
                 reason: str, missing: Sequence[str]) -> _RoutingDecision:
    return _RoutingDecision("coverage_unavailable", DecisionState.COVERAGE_UNAVAILABLE, None, assessments, None,
                            _report(scenario, registry, reason, missing), reason)


def _assess(analyzer: _ScenarioAnalyzer, scenario: _Scenario) -> CoverageAssessment:
    try:
        assessment = analyzer.assess_coverage(scenario)
    except Exception as exc:  # any analyzer failure fails closed
        raise AnalyzerFailed(f"analyzer {analyzer.analyzer_id} failed during coverage assessment") from exc
    if not isinstance(assessment, CoverageAssessment) or assessment.analyzer_id != analyzer.analyzer_id:
        raise AnalyzerFailed(f"analyzer {analyzer.analyzer_id} returned an invalid coverage assessment")
    return assessment


def _route(scenario: _Scenario, registry: _AnalyzerRegistry, ids: Callable[[], str]) -> _RoutingDecision:
    if scenario.type_status not in (TypeStatus.DECLARED, TypeStatus.CONFIRMED) or scenario.scenario_type is None:
        return _RoutingDecision("needs_clarification", DecisionState.NEEDS_CLARIFICATION, None, (), None, None,
                                "the scenario type is not declared or confirmed")
    if scenario.scenario_type == ScenarioType.OTHER:
        return _unavailable(scenario, registry, (), "the scenario type is other: none of the recognized types",
                            ["an analyzer for this kind of scenario"])

    assessments = tuple(_assess(analyzer, scenario) for analyzer in registry.analyzers)
    of_type = [
        (analyzer, assessment) for analyzer, assessment in zip(registry.analyzers, assessments, strict=True)
        if scenario.scenario_type in analyzer.scenario_types
    ]
    supported = sorted((a for a, s in of_type if s.result == CoverageResult.SUPPORTED), key=lambda a: a.analyzer_id)
    if len(supported) == 1:
        chosen = supported[0]
        return _RoutingDecision("routed", DecisionState.DETECTED, (chosen.analyzer_id, chosen.version), assessments,
                                None, None, f"routed to {chosen.analyzer_id}")
    if len(supported) > 1:
        options = tuple(a.analyzer_id for a in supported)
        question = _Question(ids(), "analyzer_choice", None, "More than one analyzer can handle this scenario. Which should be used?",
                             "Several analyzers report supported coverage (FR-RTE-06).", ("value",), options)
        return _RoutingDecision("needs_clarification", DecisionState.NEEDS_CLARIFICATION, None, assessments, question, None,
                                "more than one analyzer is supported")
    if any(s.result == CoverageResult.NEEDS_INPUT for _, s in of_type):
        return _RoutingDecision("needs_clarification", DecisionState.NEEDS_CLARIFICATION, None, assessments, None, None,
                                "an analyzer for this type needs more input")
    if not of_type:
        return _unavailable(scenario, registry, assessments, f"no registered analyzer handles {scenario.scenario_type}",
                            [f"an analyzer for {scenario.scenario_type}"])
    reasons = sorted({reason for _, s in of_type for reason in s.reasons})
    return _unavailable(scenario, registry, assessments, "; ".join(reasons) or "no analyzer is applicable", reasons)
