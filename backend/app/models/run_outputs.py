"""Run outputs: `AnalyzerRunOutput` (AGENT_CONTRACTS.md §3.6) and `RunOutputs` (§8.3) (M8 batch 8A).

`RunOutputs` is the document every run-output pointer addresses (P-07) and the
position catalogue covers (`app.models.output_layout`). It holds values only;
the run's single trace (L-2) and its dossier live on the run record, which is
built later. Every run builds and validates a dossier (C-02, owner decision D5, 2026-11-01).

Checked here: the transport section note is given exactly when there are no
transport estimates (FR-TRN-09); exactly one rule pack is selected and the
versions record it (REG-1, C-09); every candidate has a compliance result from
that pack and nothing else does (FR-GDP-02); the recommendation is a candidate
or null. That the
recommendation is the highest-ranked compliant candidate (FR-DOS-04) is checked
where it is selected (`app.recovery.selection`) and again by the dossier validator.
"""

from typing import Any, Literal, Self

from pydantic import model_validator

from app.models.common import ContractModel, Key
from app.models.compliance import ComplianceResult
from app.models.inventory import InventoryImpact, UnknownInventoryImpact
from app.models.provenance import TracedValue
from app.models.recovery import PlannerResult
from app.models.transport import TtceResult
from app.models.versions import VersionSet

NO_ROUTE_PLAN_NOTE = "Not available: no route plan in this scenario"  # FR-TRN-09


class RulePackSelection(ContractModel):
    rule_pack_id: Key
    rule_pack_version: Key


class AnalyzerRunOutput(ContractModel):
    transport_estimates: TtceResult | None  # null without a route plan (FR-TRN-09)
    transport_section_note: str | None
    baseline_arrival: TracedValue[Any]  # direct (echo), derived (alias of /derived_inputs), or the TTCE current plan (alias)
    baseline_impact: InventoryImpact | UnknownInventoryImpact
    recovery: PlannerResult  # N-1: pointers read /analyzer_output/recovery/candidates/{candidate_id}
    rule_pack_selection: list[RulePackSelection]
    versions: VersionSet

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.transport_estimates is None) != (self.transport_section_note is not None):
            raise ValueError("the transport section note is given exactly when there are no transport estimates (FR-TRN-09)")
        if len(self.rule_pack_selection) != 1:
            raise ValueError("exactly one rule pack is selected per run (REG-1)")
        (pack,) = self.rule_pack_selection
        if [(p.rule_pack_id, p.rule_pack_version) for p in self.versions.rule_packs] != [(pack.rule_pack_id, pack.rule_pack_version)]:
            raise ValueError("the versions must record exactly the selected rule pack (C-09)")
        return self


class RunOutputs(ContractModel):
    derived_inputs: dict[Key, TracedValue[Any]]  # SEN-DER-01 outputs, keyed by input name (owner decision 2026-10-31)
    analyzer_output: AnalyzerRunOutput
    compliance_results: dict[Key, ComplianceResult]
    recommended_candidate_id: Key | None  # traced by REC-SELECT-01, null included
    recommendation_rule: Literal["highest_ranked_compliant"]

    @model_validator(mode="after")
    def _check(self) -> Self:
        candidates = set(self.analyzer_output.recovery.candidates)
        if set(self.compliance_results) != candidates:
            raise ValueError("every candidate has exactly one compliance result (FR-GDP-02)")
        (pack,) = self.analyzer_output.rule_pack_selection
        for key, result in self.compliance_results.items():
            if result.candidate_id != key:
                raise ValueError(f"compliance result {key!r} is keyed by another candidate ID (L-1)")
            if (result.rule_pack_id, result.rule_pack_version) != (pack.rule_pack_id, pack.rule_pack_version):
                raise ValueError(f"compliance result {key!r} is not from the selected rule pack")
        if self.recommended_candidate_id is not None and self.recommended_candidate_id not in candidates:
            raise ValueError("the recommendation must be one of the run's candidates")
        return self
