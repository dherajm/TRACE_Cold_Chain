"""Audit entry (AGENT_CONTRACTS.md §11.7; FR-AUD-02 to FR-AUD-06).

The fields are exactly those of contracts §11.7 (owner decision D6, 2026-11-01).
The orchestrator's audit writer (M9) creates entries; the dossier shows them in
section 10, which is rendered from the audit log and is outside the hash
(ADR-09B). `action` is a free string until the P-44 vocabulary is decided.

Checked here: an LLM output (`sap_genai_hub`) is marked non-authoritative and
names its model (FR-AUD-06); `trace_workflow`, the workflow-only source, is
accepted only on a pure state transition, which records a `new_state` (D-D).
"""

from typing import Annotated, Self

from pydantic import Field, Strict, model_validator

from app.models.common import ClientScenarioKey, ContractModel, DecisionState, Id, Source, UtcTimestamp

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]


class AuditEntry(ContractModel):
    audit_id: Annotated[int, Strict(), Field(ge=1)]  # sequential
    timestamp: UtcTimestamp
    decision_id: ClientScenarioKey | None  # null for events without a decision, such as logins
    actor: NonBlank  # a component name or the session user ID
    action: NonBlank  # vocabulary: P-44 (open)
    previous_state: DecisionState | None
    new_state: DecisionState | None
    input_summary: str  # never secrets (FR-AUD-05)
    output_summary: str
    rule_set_version: str | None
    analyzer_id: str | None
    analyzer_version: str | None
    variant_id: Id | None
    run_id: Id | None
    dossier_version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None
    source: Source  # trace_workflow for pure state transitions (D-D)
    authoritative: bool | None
    model_name: str | None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.source == Source.SAP_GENAI_HUB and (self.authoritative is not False or not self.model_name):
            raise ValueError("an LLM output is audited with authoritative = false and its model_name (FR-AUD-06)")
        if self.source == Source.TRACE_WORKFLOW and self.new_state is None:
            raise ValueError("trace_workflow is only for pure state transitions, which have a new_state (D-D)")
        return self
