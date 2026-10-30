"""A test-only stub analyzer (spec §6.5 rule 5; ARCH-03; AC-24). It never appears in the production registry."""

from dataclasses import dataclass

from app.models.common import Basis, CoverageResult, ScenarioSubtype, ScenarioType
from app.models.routing import CoverageAssessment, InputSchemaField
from app.models.scenario import _Scenario

STUB_FIELD = InputSchemaField(
    name="stub_metric", type="integer", unit=None, required=True, required_group=None,
    accepted_bases=[Basis.USER_PROVIDED], derivation=None, allows_unknown=False,
)


@dataclass
class StubAnalyzer:
    analyzer_id: str = "stub_analyzer"
    version: str = "stub-v1"
    scenario_types: tuple[ScenarioType, ...] = (ScenarioType.DEMAND_SHOCK,)
    subtypes: tuple[ScenarioSubtype, ...] = ()
    result: CoverageResult | None = None  # fixed result; None: supported when its type matches
    fail: bool = False

    def input_schema(self) -> tuple[InputSchemaField, ...]:
        return (STUB_FIELD,)

    def assess_coverage(self, scenario: _Scenario) -> CoverageAssessment:
        if self.fail:
            raise RuntimeError("stub failure")
        result = self.result or (
            CoverageResult.SUPPORTED if scenario.scenario_type in self.scenario_types else CoverageResult.NOT_APPLICABLE
        )
        return CoverageAssessment(analyzer_id=self.analyzer_id, analyzer_version=self.version, result=result,
                                  reasons=[f"stub says {result}"], missing_inputs=[], conflicts=[])
