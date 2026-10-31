"""The decision record (AGENT_CONTRACTS.md §11.3; spec §7.8; owner decision D-C, 2026-10-31).

A workflow-only record: it holds state and pointers, not data lineage, so its
source is `trace_workflow`. The recommendation's provenance is on the linked
run, dossier, and recommendation claim; the approver, comment, reasons, and
times are in the user-action audit entries the outcome fields point to.
"""

from typing import Literal, Self

from pydantic import model_validator

from app.models.common import ClientScenarioKey, ContractModel, DecisionState, Id, Key, Source, UtcTimestamp


class AnalyzerRef(ContractModel):
    analyzer_id: Key
    analyzer_version: Key


class Approval(ContractModel):
    candidate_id: Key
    dossier_version: str
    audit_id: int


class AuditPointer(ContractModel):
    audit_id: int


class Execution(ContractModel):
    source: Literal["simulated"]  # FR-ORC-07: no external system is called
    executed_by: Id
    executed_at: UtcTimestamp


class DecisionRecord(ContractModel):
    decision_id: ClientScenarioKey  # equals scenario_id
    state: DecisionState
    analyzer: AnalyzerRef | None
    workspace_id: ClientScenarioKey | None
    decision_variant_id: Id | None
    current_run_id: Id | None
    current_dossier_version: str | None
    recommended_candidate_id: Key | None
    source: Source
    approval: Approval | None
    rejection: AuditPointer | None
    execution: Execution | None
    withdrawal: AuditPointer | None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.source != Source.TRACE_WORKFLOW:
            raise ValueError("the decision record is workflow-only: source trace_workflow (D-C)")
        if (self.approval is not None) != (self.state in (DecisionState.APPROVED, DecisionState.EXECUTED_SIMULATED)):
            raise ValueError("an approval is recorded exactly when the decision is approved or executed")
        if (self.rejection is not None) != (self.state == DecisionState.REJECTED):
            raise ValueError("a rejection is recorded exactly when the decision is rejected")
        if (self.execution is not None) != (self.state == DecisionState.EXECUTED_SIMULATED):
            raise ValueError("an execution is recorded exactly when the decision is executed")
        if (self.withdrawal is not None) != (self.state == DecisionState.WITHDRAWN):
            raise ValueError("a withdrawal is recorded exactly when the decision is withdrawn")
        if self.state == DecisionState.PENDING_APPROVAL and (self.current_run_id is None or self.current_dossier_version is None):
            raise ValueError("a pending decision points at its current run and dossier version")
        return self
