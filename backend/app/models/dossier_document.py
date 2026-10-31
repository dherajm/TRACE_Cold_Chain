"""Decision dossier contracts and claim helpers (AGENT_CONTRACTS.md §10.3, §10.4; spec §7.7; FR-DOS-01 to FR-DOS-10).

`DossierRequest` is the M7 form of contracts §10.3 (owner decision 2026-10-31):
until M8 builds `AnalyzerRunOutput` and M9 the scenario record and audit log, it
carries the contract outputs that exist (the TTCE result, baseline arrival and
impact, Planner and Compliance results, the recommendation, the trace, and the
scenario's facts with its declared type). Section 10 (audit history) is shown
from `audit_history` when given, and is otherwise "Not available"; it is outside
the hash (ADR-09B), and the orchestrator re-renders it when the dossier is read
(`app.dossier.builder.with_audit_history`, owner decision D6, 2026-11-01).

Claims are built here so that both the Dossier Builder and an analyzer's dossier
content can make them without importing each other. A claim's references are
the complete transitive closure (D-F), computed by an injected resolver because
the closure lives in `app.traces`. Claim IDs are derived from the section and a
stable key, like trace IDs (T-1; owner decision 2026-10-31, an ADR-25 exception):
claims sit in the hashed sections, so identical runs must give identical IDs.
"""

import hashlib
from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from app.models.common import (
    Basis,
    ClaimKind,
    ContractModel,
    Id,
    Key,
    ScenarioSubtype,
    ScenarioType,
    Source,
    UtcTimestamp,
)
from app.models.audit import AuditEntry
from app.models.compliance import ComplianceResult
from app.models.dossier import ClaimReferences, MaterialClaim
from app.models.evidence import EvidenceRecord
from app.models.facts import Fact
from app.models.inventory import InventoryImpact, UnknownInventoryImpact
from app.models.provenance import IntegerJsonValue, SupportingInput, TracedValue
from app.models.recovery import PlannerResult
from app.models.traces import TraceEntry, run_output_input
from app.models.transport import TtceResult
from app.models.versions import VersionSet

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]
DOSSIER_VERSION_PATTERN = r"^[0-9a-f]{64}$"

SECTION_TITLES = {
    1: "Scenario summary",
    2: "Evidence references",
    3: "Baseline impact",
    4: "Options comparison",
    5: "Compliance results",
    6: "Recommendation and rationale",
    7: "Alternatives",
    8: "Assumptions, uncertainties, and limitations",
    9: "Required human approval",
    10: "Audit history",
}

# A resolver returns the claim's complete references, or None with the resolution errors (D-F).
ClosureResolver = Callable[[str | None, Sequence[SupportingInput]], tuple[ClaimReferences | None, tuple[str, ...]]]


class DossierBlocked(ValueError):
    """A dossier part cannot be built without inventing provenance; an open decision or a missing model blocks it."""


class DossierSection(ContractModel):
    number: Annotated[int, Field(ge=1, le=10)]
    title: NonBlank
    available: bool
    not_available_reason: NonBlank | None
    claims: list[MaterialClaim]
    content: dict[str, IntegerJsonValue]  # labels, IDs, statuses, and claim references; numbers appear only as claims

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.available == (self.not_available_reason is not None):
            raise ValueError("a section gives a reason exactly when it is not available (FR-DOS-10)")
        if not self.available and self.claims:
            raise ValueError("an unavailable section has no claims; it is never filled with an estimate")
        if any(claim.section != self.number for claim in self.claims):
            raise ValueError("a section holds only its own claims")
        return self


class Dossier(ContractModel):
    sections: list[DossierSection]  # ten, in order; `validate_dossier` reports gaps as missing_section
    dossier_version: Annotated[str, Field(pattern=DOSSIER_VERSION_PATTERN)]  # SHA-256 of the hash view (ADR-09A/B)
    versions: VersionSet
    recommended_candidate_id: Key | None
    approvable_candidate_ids: list[Key]  # compliant candidates (section 9), code-point order
    required_role: Literal["approver"]
    simulated_notice: bool
    run_id: Id
    variant_id: Id
    generated_at: UtcTimestamp


class DossierRequest(ContractModel):
    """Contracts §10.3 in its M7 form: the existing contract outputs in place of `AnalyzerRunOutput` (until M8)."""

    scenario_type: ScenarioType
    scenario_subtype: ScenarioSubtype | None
    scenario_facts: list[Fact]  # the scenario's active facts
    fact_claim_kinds: dict[str, ClaimKind]  # section 1 claim kind of each numeric input, by name, from the analyzer schema
    run_id: Id
    variant_id: Id
    transport_estimates: TtceResult | None  # null without a route plan (FR-TRN-09)
    transport_section_note: NonBlank | None  # "Not available: no route plan in this scenario" when null
    baseline_arrival: TracedValue[Any]
    baseline_impact: InventoryImpact | UnknownInventoryImpact
    recovery: PlannerResult
    analyzer_claims: list[MaterialClaim]  # sections 3 and 4, from the analyzer's dossier content
    compliance_results: dict[Key, ComplianceResult]
    recommended_candidate_id: Key | None
    evidence_records: list[EvidenceRecord]
    trace: list[TraceEntry]
    versions: VersionSet
    required_acknowledgements: list[NonBlank]
    audit_history: list[AuditEntry] | None  # section 10; None until the M9 audit log exists (D6)
    now: UtcTimestamp

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.transport_estimates is None) != (self.transport_section_note is not None):
            raise ValueError("a section note is given exactly when there are no transport estimates (FR-TRN-09)")
        if any(claim.section not in (3, 4) for claim in self.analyzer_claims):
            raise ValueError("analyzer claims belong to sections 3 and 4")
        if set(self.compliance_results) != set(self.recovery.candidates):
            raise ValueError("every candidate has a compliance result (FR-GDP-02)")
        return self


# --- Claims ----------------------------------------------------------------------------------------------------


def claim_id_for(section: int, key: str) -> str:
    """A claim's ID: "cl-" and the first 32 hex digits of SHA-256 of its section and stable key."""
    return "cl-" + hashlib.sha256(f"{section}|{key}".encode()).hexdigest()[:32]


def _references(resolve: ClosureResolver, trace_id: str | None, inputs: Sequence[SupportingInput], what: str
                ) -> ClaimReferences:
    references, errors = resolve(trace_id, inputs)
    if references is None or errors:
        raise DossierBlocked(f"{what}: its references cannot be resolved: {'; '.join(errors)}")
    return references


def value_claim(*, section: int, kind: ClaimKind, key: str, text: str, value: "TracedValue[Any]",
                resolve: ClosureResolver) -> MaterialClaim:
    """A claim fully represented by a value: its basis, source, and inputs are the value's (P-51)."""
    carried = TracedValue[IntegerJsonValue].model_validate(value.model_dump(mode="json"))
    references = _references(resolve, carried.trace_id, carried.supporting_inputs, key)
    if carried.basis == Basis.DERIVED and not references.trace_ids:
        raise DossierBlocked(f"{key}: a derived value with no trace entry cannot be a material claim (FR-DOS-02)")
    return MaterialClaim(claim_id=claim_id_for(section, key), section=section, kind=kind, text=text, value=carried,
                         basis=carried.basis, supporting_inputs=list(carried.supporting_inputs), source=carried.source,
                         references=references)


def statement_claim(*, section: int, kind: ClaimKind, key: str, text: str, basis: Basis, source: Source,
                    inputs: Sequence[SupportingInput], resolve: ClosureResolver) -> MaterialClaim:
    """A claim without a value (for example a rule result or a rank): it keeps its own provenance (P-51 rule 3)."""
    references = _references(resolve, None, inputs, key)
    return MaterialClaim(claim_id=claim_id_for(section, key), section=section, kind=kind, text=text, value=None,
                         basis=basis, supporting_inputs=list(inputs), source=source, references=references)


def output_claim(*, section: int, kind: ClaimKind, key: str, text: str, pointer: str, value: IntegerJsonValue,
                 entries: Mapping[str, TraceEntry], resolve: ClosureResolver) -> MaterialClaim:
    """A claim about a traced output held as a plain value (a rank, a rule result, the recommendation).

    It has no `TracedValue`, so it keeps its own provenance (P-51 rule 3): it reads the output, its
    source is the producing entry's, and its references are that entry's closure.
    """
    entry = entries[pointer]
    return statement_claim(section=section, kind=kind, key=key, text=text, basis=Basis.DERIVED, source=entry.source,
                           inputs=[run_output_input(pointer, basis=Basis.DERIVED, value=value, rule_ids=[])],
                           resolve=resolve)


def describe(value: "TracedValue[Any]") -> str:
    """How a value is shown: "Unknown" when unknown (FR-DOS-03), its null meaning, or the value and unit."""
    if value.basis == Basis.UNKNOWN:
        return "Unknown"
    if value.value is None:
        return {"does_not_occur": "does not occur", "unbounded": "unbounded", "empty_horizon": "empty horizon",
                "not_needed": "not needed", "not_applicable": "not applicable"}[value.null_meaning or "not_applicable"]
    raw = value.model_dump(mode="json")["value"]
    if isinstance(raw, dict) and {"amount_minor", "currency"} <= set(raw):
        return f"{raw['amount_minor']} {raw['currency']} minor units"
    return f"{raw} {value.unit}" if value.unit else str(raw)
