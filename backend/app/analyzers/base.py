"""The analyzer interface (spec §6.4; AGENT_CONTRACTS.md §3.4).

Every operation is pure. M6 implements the members routing needs: identity,
types, the input schema, and `assess_coverage`. `control_catalog`,
`required_data`, `run`, `ranking_keys`, and `dossier_content` arrive with the
workspace and run composition (M8).
"""

from typing import Protocol

from app.models.common import ScenarioSubtype, ScenarioType
from app.models.routing import AnalyzerSchemaRef, CoverageAssessment, InputSchemaField
from app.models.scenario import _Scenario


class _ScenarioAnalyzer(Protocol):
    @property
    def analyzer_id(self) -> str: ...

    @property
    def version(self) -> str: ...

    @property
    def scenario_types(self) -> tuple[ScenarioType, ...]: ...

    @property
    def subtypes(self) -> tuple[ScenarioSubtype, ...]: ...

    def input_schema(self) -> tuple[InputSchemaField, ...]: ...

    def assess_coverage(self, scenario: _Scenario) -> CoverageAssessment: ...


def _schema_ref(analyzer: _ScenarioAnalyzer) -> AnalyzerSchemaRef:
    """What the interpreter needs from a registered analyzer (contracts §2.3)."""
    return AnalyzerSchemaRef(
        analyzer_id=analyzer.analyzer_id,
        version=analyzer.version,
        scenario_types=list(analyzer.scenario_types),
        subtypes=list(analyzer.subtypes),
        input_schema=list(analyzer.input_schema()),
    )
