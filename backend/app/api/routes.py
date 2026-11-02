"""HTTP endpoints (Technical Design §7.2 rows 1 to 24 and 26; spec §10.15, §10.17; FR-API-*, FR-AUTH-*).

Each handler parses the request, takes the bearer token from the
`Authorization` header (never the query string, EC-AUTH-10), calls exactly one
orchestrator method, and returns its typed result. Handlers are synchronous
(ADR-17) and hold no business logic: sessions, roles, guards, and audit are the
orchestrator's. `201` when a resource is created; `200` otherwise, including an
identical scenario replay (FR-SEN-14). The workspace ID is the scenario ID (P-31).
The Optional explanation (row 25) and the Should run list and replay (rows 27, 28)
are not built.
"""

import dataclasses
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response

from app.api.views import (
    ApproveRequest,
    ClarificationsRequest,
    DecisionVariantRequest,
    EditRequest,
    IntakeExtractionRequest,
    IntakeExtractionResponse,
    LoginRequest,
    LoginResponse,
    MeResponse,
    QuestionView,
    ReasonRequest,
    ScenarioView,
    VariantRequest,
    VariantResponse,
    WorkspaceView,
)
from app.models.audit import AuditEntry
from app.models.decision import DecisionRecord
from app.models.dossier_document import Dossier
from app.models.evidence import EvidenceRecord
from app.models.workspace import ComparisonView, Run
from app.orchestrator.orchestrator import DecisionOrchestrator, DomainError

router = APIRouter()


def orchestrator(request: Request) -> DecisionOrchestrator:
    return request.app.state.orchestrator  # type: ignore[no-any-return]


def bearer(authorization: str | None = Header(default=None)) -> str | None:
    """The session token from `Authorization: Bearer <token>`; anything else is no token (401 downstream)."""
    if authorization is None:
        return None
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


Orchestrator = Depends(orchestrator)
Token = Depends(bearer)


def _scenario_view(o: DecisionOrchestrator, token: str | None, scenario_id: str) -> ScenarioView:
    record, scenario = o.get_scenario(token, scenario_id)
    return ScenarioView(
        decision=record, scenario_type=scenario.scenario_type, scenario_subtype=scenario.scenario_subtype,
        type_status=scenario.type_status, facts=o.facts_of(scenario), missing_inputs=list(scenario.missing_inputs),
        conflicts=list(scenario.conflicts),
        questions=[QuestionView(**{**dataclasses.asdict(q), "accepted_answer_forms": list(q.accepted_answer_forms),
                                   "options": None if q.options is None else list(q.options)})
                   for q in scenario.clarification_questions])


# --- Authentication (rows 1 to 3) ------------------------------------------------------------------------------------


@router.post("/auth/demo-login", response_model=LoginResponse)
def login(body: LoginRequest, o: DecisionOrchestrator = Orchestrator) -> LoginResponse:
    token, user_id, role = o.login(body.user_id, body.password)
    return LoginResponse(token=token, user_id=user_id, role=role)


@router.post("/auth/logout")
def logout(token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> dict[str, Any]:
    if token is None:
        raise DomainError("UNAUTHENTICATED", "no valid session")
    o.logout(token)
    return {}


@router.get("/auth/me", response_model=MeResponse)
def me(token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> MeResponse:
    session = o.sessions.get(token, o.clock())
    if session is None:
        raise DomainError("UNAUTHENTICATED", "a valid session is required")
    return MeResponse(user_id=session.user_id, role=session.role, auth_mode="demo")


# --- Scenarios, clarifications, evidence (rows 4 to 9) ----------------------------------------------------------------


@router.post("/intake/extract", response_model=IntakeExtractionResponse)
def extract_intake(body: IntakeExtractionRequest, request: Request, token: str | None = Token,
                   o: DecisionOrchestrator = Orchestrator) -> IntakeExtractionResponse:
    result = o.extract_intake(token, body.description, enabled=request.app.state.settings.llm_enabled,
                              timeout=request.app.state.settings.llm_timeout_seconds)
    return IntakeExtractionResponse(**result)


@router.post("/scenarios", response_model=ScenarioView, status_code=201)
def submit_scenario(response: Response, raw: dict[str, Any] = Body(...), token: str | None = Token,
                    o: DecisionOrchestrator = Orchestrator) -> ScenarioView:
    scenario_id = raw.get("scenario_id")
    replay = isinstance(scenario_id, str) and o.has_scenario(scenario_id)
    record = o.submit_scenario(token, raw)
    if replay:
        response.status_code = 200  # the identical replay (FR-SEN-14)
    return _scenario_view(o, token, record.decision_id)


@router.get("/scenarios/{scenario_id}", response_model=ScenarioView)
def get_scenario(scenario_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> ScenarioView:
    return _scenario_view(o, token, scenario_id)


@router.post("/scenarios/{scenario_id}/clarifications", response_model=ScenarioView)
def clarifications(scenario_id: str, body: ClarificationsRequest, token: str | None = Token,
                   o: DecisionOrchestrator = Orchestrator) -> ScenarioView:
    o.submit_clarifications(token, scenario_id, answers=[a.model_dump() for a in body.answers],
                            confirmations=[tuple(c) for c in body.confirmations],  # type: ignore[misc]
                            type_confirmation=None if body.type_confirmation is None else body.type_confirmation.model_dump())
    return _scenario_view(o, token, scenario_id)


@router.post("/scenarios/{scenario_id}/evidence", response_model=EvidenceRecord, status_code=201)
def add_evidence(scenario_id: str, raw: dict[str, Any] = Body(...), token: str | None = Token,
                 o: DecisionOrchestrator = Orchestrator) -> EvidenceRecord:
    return o.add_evidence(token, scenario_id, raw)


@router.post("/evidence/{evidence_id}/verify", response_model=EvidenceRecord)
def verify_evidence(evidence_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> EvidenceRecord:
    return o.verify_evidence_by_id(token, evidence_id)


@router.post("/scenarios/{scenario_id}/withdraw", response_model=ScenarioView)
def withdraw(scenario_id: str, body: ReasonRequest, token: str | None = Token,
             o: DecisionOrchestrator = Orchestrator) -> ScenarioView:
    o.withdraw(token, scenario_id, body.reason)
    return _scenario_view(o, token, scenario_id)


# --- Reference (rows 10, 11) -------------------------------------------------------------------------------------------


@router.get("/analyzers")
def analyzers(token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> list[dict[str, Any]]:
    return o.list_analyzers(token)


@router.get("/datasets/network")
def network(token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> dict[str, Any]:
    return o.network_dataset(token)


# --- Workspaces, variants, runs (rows 12 to 17) -------------------------------------------------------------------------


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceView)
def workspace(workspace_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> WorkspaceView:
    found, variants, controls = o.get_workspace(token, workspace_id)
    return WorkspaceView(workspace=found, variants=variants, controls=controls)


@router.post("/workspaces/{workspace_id}/variants", response_model=VariantResponse, status_code=201)
def create_variant(workspace_id: str, body: VariantRequest, token: str | None = Token,
                   o: DecisionOrchestrator = Orchestrator) -> VariantResponse:
    run = o.create_variant(token, workspace_id, body.source_variant_id, body.name)
    _, variants, _ = o.get_workspace(token, workspace_id)
    return VariantResponse(variant=next(v for v in variants if v.variant_id == run.variant_id), run=run)


@router.patch("/workspaces/{workspace_id}/variants/{variant_id}", response_model=Run)
def edit_variant(workspace_id: str, variant_id: str, body: EditRequest, token: str | None = Token,
                 o: DecisionOrchestrator = Orchestrator) -> Run:
    return o.edit_variant(token, workspace_id, variant_id, body.edits)


@router.post("/workspaces/{workspace_id}/variants/{variant_id}/reset", response_model=Run)
def reset_variant(workspace_id: str, variant_id: str, token: str | None = Token,
                  o: DecisionOrchestrator = Orchestrator) -> Run:
    return o.reset_variant(token, workspace_id, variant_id)


@router.get("/runs/{run_id}", response_model=Run)
def get_run(run_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> Run:
    return o.get_run(token, run_id)


@router.get("/workspaces/{workspace_id}/compare", response_model=ComparisonView)
def compare(workspace_id: str, variants: str = Query(...), token: str | None = Token,
            o: DecisionOrchestrator = Orchestrator) -> ComparisonView:
    return o.compare_variants(token, workspace_id, [v for v in variants.split(",") if v])


# --- Decisions (rows 18 to 24) -------------------------------------------------------------------------------------------


@router.post("/decisions/{decision_id}/decision-variant", response_model=DecisionRecord)
def decision_variant(decision_id: str, body: DecisionVariantRequest, token: str | None = Token,
                     o: DecisionOrchestrator = Orchestrator) -> DecisionRecord:
    return o.set_decision_variant(token, decision_id, body.variant_id)


@router.get("/decisions/{decision_id}", response_model=DecisionRecord)
def get_decision(decision_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> DecisionRecord:
    return o.get_decision(token, decision_id)


@router.get("/decisions/{decision_id}/dossier", response_model=Dossier)
def get_dossier(decision_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> Dossier:
    return o.get_dossier(token, decision_id)


@router.post("/decisions/{decision_id}/approve", response_model=DecisionRecord)
def approve(decision_id: str, body: ApproveRequest, token: str | None = Token,
            o: DecisionOrchestrator = Orchestrator) -> DecisionRecord:
    return o.approve(token, decision_id, candidate_id=body.candidate_id, dossier_version=body.dossier_version,
                     comment=body.comment, acknowledgements=body.acknowledgements)


@router.post("/decisions/{decision_id}/reject", response_model=DecisionRecord)
def reject(decision_id: str, body: ReasonRequest, token: str | None = Token,
           o: DecisionOrchestrator = Orchestrator) -> DecisionRecord:
    return o.reject(token, decision_id, body.reason)


@router.post("/decisions/{decision_id}/execute", response_model=DecisionRecord)
def execute(decision_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> DecisionRecord:
    return o.execute(token, decision_id)


@router.get("/decisions/{decision_id}/audit", response_model=list[AuditEntry])
def audit(decision_id: str, token: str | None = Token, o: DecisionOrchestrator = Orchestrator) -> list[AuditEntry]:
    return o.get_audit(token, decision_id)


# --- Health (row 26) -----------------------------------------------------------------------------------------------------


@router.get("/health")
def health(request: Request, o: DecisionOrchestrator = Orchestrator) -> dict[str, Any]:
    return o.health(llm_enabled=request.app.state.settings.llm_enabled)
