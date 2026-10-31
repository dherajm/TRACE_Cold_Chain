"""Coverage assessment of the `transport_disruption` analyzer (spec §6.5; FR-TRN-06; contracts §3.7).

- Another scenario type or subtype: `not_applicable`.
- A known regulatory profile other than `gdp_cold_chain`: `not_applicable`,
  "no rule pack for this regulatory profile" (EC-RTE-07). `none_declared` is
  Should (FR-CMP-04) and is not implemented.
- Missing inputs or unresolved conflicts the interpreter found for this
  analyzer (including a missing profile): `needs_input`.
- Otherwise `supported`.

Analyzer-specific conflict checks that need the TTCE, such as a direct
arrival day against the current route's estimate (EC-SEN-15, architecture
ADR-29), need network data and arrive with `required_data` and `run` (M8).
"""

from app.analyzers.transport_disruption.schema import ANALYZER_ID, ANALYZER_VERSION, INPUT_SCHEMA
from app.models.common import CoverageResult, RegulatoryProfile, ScenarioSubtype, ScenarioType, TypeStatus
from app.models.routing import CoverageAssessment
from app.models.scenario import _Scenario

SUBTYPES = (ScenarioSubtype.ROUTE_DISRUPTION, ScenarioSubtype.PORT_DISRUPTION, ScenarioSubtype.SHIPMENT_DELAY)
NO_RULE_PACK = "no rule pack for this regulatory profile"

_INPUT_NAMES = {field.name for field in INPUT_SCHEMA} | {
    field.required_group.split("/")[0] for field in INPUT_SCHEMA if field.required_group
}


def _assessment(result: CoverageResult, reasons: list[str], scenario: _Scenario | None = None) -> CoverageAssessment:
    missing = [m for m in scenario.missing_inputs if m.analyzer_id == ANALYZER_ID] if scenario else []
    conflicts = [c for c in scenario.conflicts if c.input_name in _INPUT_NAMES] if scenario else []
    return CoverageAssessment(
        analyzer_id=ANALYZER_ID, analyzer_version=ANALYZER_VERSION, result=result,
        reasons=reasons, missing_inputs=missing, conflicts=conflicts,
    )


def _regulatory_profile(scenario: _Scenario) -> str | None:
    """The single usable regulatory_profile value, or None when it is missing, unknown, or in conflict.

    Uses the same usable-fact rule as the interpreter, so a user's resolution of
    a conflict is the value checked here.
    """
    if any(conflict.input_name == "regulatory_profile" for conflict in scenario.conflicts):
        return None
    values = {fact.value for fact in scenario.usable_facts("regulatory_profile")}
    return values.pop() if len(values) == 1 else None


def _assess_coverage(scenario: _Scenario) -> CoverageAssessment:
    if scenario.type_status not in (TypeStatus.DECLARED, TypeStatus.CONFIRMED):
        return _assessment(CoverageResult.NOT_APPLICABLE, ["the scenario type is not declared or confirmed"])
    if scenario.scenario_type != ScenarioType.TRANSPORT_DISRUPTION:
        return _assessment(CoverageResult.NOT_APPLICABLE, [f"{ANALYZER_ID} does not handle scenario type {scenario.scenario_type}"])
    if scenario.scenario_subtype is not None and scenario.scenario_subtype not in SUBTYPES:
        return _assessment(CoverageResult.NOT_APPLICABLE, [f"{ANALYZER_ID} does not handle subtype {scenario.scenario_subtype}"])

    profile = _regulatory_profile(scenario)
    if profile is not None and profile != RegulatoryProfile.GDP_COLD_CHAIN:
        note = " (none_declared is a Should requirement and is not implemented)" if profile == RegulatoryProfile.NONE_DECLARED else ""
        return _assessment(CoverageResult.NOT_APPLICABLE, [f"{NO_RULE_PACK}: {profile}{note}"])

    assessment = _assessment(CoverageResult.SUPPORTED, [], scenario)
    if assessment.missing_inputs or assessment.conflicts:
        reasons = [f"missing input: {m.input_name} ({m.reason})" for m in assessment.missing_inputs]
        reasons += [f"conflicting values for {c.input_name} ({c.origin})" for c in assessment.conflicts]
        return assessment.model_copy(update={"result": CoverageResult.NEEDS_INPUT, "reasons": reasons})
    return assessment.model_copy(update={"reasons": ["all required inputs are present and confirmed"]})
