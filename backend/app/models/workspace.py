"""Simulation Workspace records (AGENT_CONTRACTS.md §8.3; spec §7.5): `EffectiveInputs` (M8 batch 8B).

`EffectiveInputs` is a run's complete input snapshot: one usable fact per input
name, with its value, basis, source, and references, and the inputs the user
answered "unknown" and left missing (FR-SEN-10). In batch 8B it is the
scenario's active, confirmed, mapped facts; with a variant, its overrides
replace the baseline facts they name (`app.workspace.edits`). `Workspace`,
`Variant`, `InputEdit`, `Run`, and `ComparisonView` follow (batches 8C to 8E).
"""

from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import Field, Strict, model_validator

from app.models.common import ClientScenarioKey, Confirmation, ContractModel, ExtractionMethod, Id, Key, Source, UtcTimestamp
from app.models.dossier_document import Dossier
from app.models.facts import Fact
from app.models.inventory import InventoryImpact, UnknownInventoryImpact
from app.models.provenance import IntegerJsonValue, propagate_source
from app.models.run_outputs import RunOutputs
from app.models.traces import TraceEntry
from app.models.versions import VersionSet


class EffectiveInputs(ContractModel):
    facts: list[Fact]  # one per input name, in input-name order
    unknown_inputs: list[Key]  # answered "unknown" and left missing; never defaulted

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [fact.name for fact in self.facts]
        if names != sorted(set(names)):
            raise ValueError("one effective fact per input, in input-name order")
        for fact in self.facts:
            if fact.superseded_by is not None or fact.confirmation != Confirmation.CONFIRMED or fact.mapping_status != "mapped":
                raise ValueError(f"fact {fact.fact_id} is not usable: it must be active, confirmed, and mapped")
        if set(self.unknown_inputs) & set(names) or self.unknown_inputs != sorted(set(self.unknown_inputs)):
            raise ValueError("unknown inputs have no fact and are listed once, in order")
        return self

    def get(self, name: str) -> Fact | None:
        return next((fact for fact in self.facts if fact.name == name), None)


def effective_inputs(facts: Sequence[Fact], unknown_inputs: Sequence[str] = ()) -> EffectiveInputs:
    """The usable facts of a scenario as a run's inputs (batch 8B: no overrides yet)."""
    usable = [f for f in facts if f.superseded_by is None and f.confirmation == Confirmation.CONFIRMED
              and f.mapping_status == "mapped"]
    by_name: dict[str, Fact] = {}
    for fact in usable:
        if fact.name in by_name:
            raise ValueError(f"input {fact.name!r} has more than one usable fact: resolve the conflict first (FR-SEN-13)")
        by_name[fact.name] = fact
    return EffectiveInputs(facts=[by_name[name] for name in sorted(by_name)], unknown_inputs=sorted(set(unknown_inputs)))


# --- Workspace, variants, edits, runs, and comparison (contracts §8.3, §8.4, §8.6; M8 batches 8C to 8E) ---------------

MAX_VARIANTS = 10  # FR-WS-02, including the baseline


class Workspace(ContractModel):
    """Spec §7.5. `workspace_id` equals the scenario ID (P-31, owner decision 2026-11-01)."""

    workspace_id: ClientScenarioKey
    scenario_id: ClientScenarioKey
    baseline_variant_id: Id
    variant_ids: list[Id]
    decision_variant_id: Id

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.workspace_id != self.scenario_id:
            raise ValueError("the workspace ID is the scenario ID (P-31)")
        if not 1 <= len(self.variant_ids) <= MAX_VARIANTS or len(set(self.variant_ids)) != len(self.variant_ids):
            raise ValueError(f"a workspace has 1 to {MAX_VARIANTS} distinct variants (FR-WS-02)")
        if self.variant_ids[0] != self.baseline_variant_id or self.decision_variant_id not in self.variant_ids:
            raise ValueError("the baseline is the first variant, and the decision variant is one of the variants")
        return self


class Variant(ContractModel):
    """Spec §7.5. The baseline is immutable; overrides are `workspace_edit` facts."""

    variant_id: Id
    name: Annotated[str, Field(min_length=1, pattern=r"\S")]
    parent_variant_id: Id | None
    input_overrides: list[Fact]
    created_by: Id
    locked: bool
    is_baseline: bool

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.is_baseline and (self.input_overrides or self.parent_variant_id is not None):
            raise ValueError("the baseline variant has no parent and no overrides; it is immutable")
        if any(f.extraction_method != ExtractionMethod.WORKSPACE_EDIT for f in self.input_overrides):
            raise ValueError("overrides are workspace_edit facts")
        names = [f.name for f in self.input_overrides]
        if len(names) != len(set(names)):
            raise ValueError("one override per input")
        return self


class InputEdit(ContractModel):
    """Contracts §8.4: an edit names an input (P-32, owner decision 2026-11-01)."""

    input_name: Key
    value: IntegerJsonValue
    unit: str | None
    as_assumption: bool
    rationale: str | None
    evidence_ids: list[Id]


class Run(ContractModel):
    """Spec §7.5; contracts §8.3. Every run carries a validated dossier (C-02, D5)."""

    run_id: Id
    variant_id: Id
    sequence: Annotated[int, Strict(), Field(ge=1)]
    effective_input_snapshot: EffectiveInputs
    versions: VersionSet
    outputs: RunOutputs
    trace: list[TraceEntry]
    dossier: Dossier
    dossier_version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    changed_outputs: list[str]  # JSON Pointers, plus "/dossier_version" (AC-29 decision)
    created_by: Id
    created_at: UtcTimestamp
    replay_of: Id | None  # Should (FR-WS-08): deferred
    source: Source  # propagated over the run's outputs (contracts §1.6)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.dossier.run_id, self.dossier.variant_id) != (self.run_id, self.variant_id):
            raise ValueError("the dossier belongs to this run and variant")
        if self.dossier.dossier_version != self.dossier_version:
            raise ValueError("the run records its dossier's version")
        if self.dossier.versions != self.versions or self.outputs.analyzer_output.versions != self.versions:
            raise ValueError("the run, its outputs, and its dossier record the same versions")
        if self.dossier.recommended_candidate_id != self.outputs.recommended_candidate_id:
            raise ValueError("the dossier's recommendation is the run's")
        if self.changed_outputs != sorted(set(self.changed_outputs)):
            raise ValueError("changed_outputs are sorted, without duplicates")
        if self.replay_of is not None:
            raise ValueError("replay is deferred (FR-WS-08, Should)")
        if self.source != run_source(self.outputs):
            raise ValueError("a run's source is propagated over its outputs")
        return self


def run_source(outputs: RunOutputs) -> Source:
    """The source propagated over a run's outputs: its baseline impact, candidates, and compliance results."""
    analyzer = outputs.analyzer_output
    return propagate_source([analyzer.baseline_impact.source, *(c.source for c in analyzer.recovery.candidates.values()),
                             *(r.source for r in outputs.compliance_results.values())])


class ComparisonComplianceFinding(ContractModel):
    """One existing compliance rule result included for comparison explanation."""

    rule_id: Key
    passed: bool
    reason: str


class CandidateComparison(ContractModel):
    arrival_day: IntegerJsonValue
    transit_hours: IntegerJsonValue
    cost: IntegerJsonValue
    compliant: bool | None
    rank: int | None
    status: str
    compliance_findings: list[ComparisonComplianceFinding] = Field(default_factory=list)


class CandidateRow(ContractModel):
    candidate_id: Key
    by_variant: dict[Id, CandidateComparison]  # a variant without this candidate is absent


class InputDifference(ContractModel):
    input_name: Key
    values_by_variant: dict[Id, IntegerJsonValue]  # null: the variant has no value for the input


class ComparisonView(ContractModel):
    """Contracts §8.6 (FR-WS-07)."""

    variant_ids: list[Id]
    input_differences: list[InputDifference]
    candidates: list[CandidateRow]
    inventory_metrics: dict[Id, InventoryImpact | UnknownInventoryImpact]
    recommendation: dict[Id, Key | None]
    dossier_version: dict[Id, str]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not 2 <= len(self.variant_ids) <= 4 or len(set(self.variant_ids)) != len(self.variant_ids):
            raise ValueError("a comparison has 2 to 4 distinct variants (FR-WS-07)")
        return self
