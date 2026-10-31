"""The `transport_disruption` analyzer: the only MVP analyzer (CLAUDE.md §2.2; FR-TRN-01).

M6 provides identity, types, the input schema, and coverage. `run`, the
control catalog, `required_data`, and `dossier_content` arrive in M8.
"""

from app.analyzers.transport_disruption.coverage import SUBTYPES, _assess_coverage
from app.analyzers.transport_disruption.schema import ANALYZER_ID, ANALYZER_VERSION, INPUT_SCHEMA
from app.models.common import ScenarioSubtype, ScenarioType
from app.models.routing import CoverageAssessment, InputSchemaField
from app.models.scenario import _Scenario


class TransportDisruptionAnalyzer:
    analyzer_id = ANALYZER_ID
    version = ANALYZER_VERSION
    scenario_types: tuple[ScenarioType, ...] = (ScenarioType.TRANSPORT_DISRUPTION,)
    subtypes: tuple[ScenarioSubtype, ...] = SUBTYPES

    def input_schema(self) -> tuple[InputSchemaField, ...]:
        return INPUT_SCHEMA

    def assess_coverage(self, scenario: _Scenario) -> CoverageAssessment:
        return _assess_coverage(scenario)
