"""Request and response models of the HTTP API (Technical Design §7.2, §7.3; FR-API-20).

Requests forbid unknown fields, so a client can never send a user, role, or
approver (FR-AUTH-06). Responses are contract models, so `source`, `basis`, and
`supporting_inputs` are never dropped (FR-API-20).
"""

from typing import Any

from app.models.common import ContractModel, Role, ScenarioSubtype, ScenarioType, TypeStatus
from app.models.decision import DecisionRecord
from app.models.facts import Fact
from app.models.routing import EvaluatedControl
from app.models.scenario import Conflict, MissingInput
from app.models.workspace import InputEdit, Run, Variant, Workspace


class LoginRequest(ContractModel):
    user_id: str
    password: str


class LoginResponse(ContractModel):
    token: str
    user_id: str
    role: Role


class MeResponse(ContractModel):
    user_id: str
    role: Role
    auth_mode: str


class QuestionView(ContractModel):
    question_id: str
    target: str
    target_ref: str | None
    prompt: str
    reason: str
    accepted_answer_forms: list[str]
    options: list[str] | None


class ScenarioView(ContractModel):
    decision: DecisionRecord
    scenario_type: ScenarioType | None
    scenario_subtype: ScenarioSubtype | None
    type_status: TypeStatus
    facts: list[Fact]
    missing_inputs: list[MissingInput]
    conflicts: list[Conflict]
    questions: list[QuestionView]


class IntakeExtractionRequest(ContractModel):
    description: str


class FactProposal(ContractModel):
    field_name: str
    value: Any
    unit: str | None
    source_text: str


class IntakeExtractionResponse(ContractModel):
    facts: list[FactProposal]
    suggested_type: str | None
    suggested_subtype: str | None


class AnswerRequest(ContractModel):
    question_id: str
    form: str
    value: Any = None
    unit: str | None = None
    rationale: str | None = None
    evidence_ids: list[str] = []


class TypeConfirmationRequest(ContractModel):
    scenario_type: str
    subtype: str | None = None


class ClarificationsRequest(ContractModel):
    answers: list[AnswerRequest] = []
    confirmations: list[tuple[str, bool]] = []
    type_confirmation: TypeConfirmationRequest | None = None


class ReasonRequest(ContractModel):
    reason: str


class VariantRequest(ContractModel):
    source_variant_id: str
    name: str


class VariantResponse(ContractModel):
    variant: Variant
    run: Run


class EditRequest(ContractModel):
    edits: list[InputEdit]


class WorkspaceView(ContractModel):
    workspace: Workspace
    variants: list[Variant]
    controls: list[EvaluatedControl]


class DecisionVariantRequest(ContractModel):
    variant_id: str


class ApproveRequest(ContractModel):
    candidate_id: str
    dossier_version: str
    comment: str | None = None
    acknowledgements: list[str] = []


class ErrorDetail(ContractModel):
    code: str
    message: str
    field: str | None


class ErrorResponse(ContractModel):
    error: ErrorDetail
