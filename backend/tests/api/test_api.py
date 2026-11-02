"""HTTP API (Phase 4 / M10; Technical Design §7, §13; spec §10.15, §10.17, §15.1 to §15.5).

The whole pipeline through HTTP on an in-memory orchestrator: AC-04 to AC-09, AC-18, AC-25 through the API;
the error body and status table (ADR-15, P-43, C-07, ADR-16 / P-42, P-15, P-33); identity only from the session
(FR-AUTH-06, EC-AUTH-10); FR-API-19 health; FR-API-20 source and basis on records; CORS (FR-AUTH-10).
"""

from collections.abc import Iterator
from io import BytesIO
import json
from typing import Any
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

from app.llm import intake as llm_intake
from app.config import Settings
from app.main import create_app
from app.orchestrator.persistence import repositories as repo
from tests.orchestrator.harness import TEST_PASSWORDS, fact, insulin_input, make, tf1_input

ORIGIN = "http://localhost:5173"


@pytest.fixture
def client() -> Iterator[TestClient]:
    orchestrator, _ = make()
    with TestClient(create_app(Settings(cors_origin=ORIGIN), orchestrator=orchestrator)) as test_client:
        yield test_client


def auth(client: TestClient, user: str) -> dict[str, str]:
    reply = client.post("/auth/demo-login", json={"user_id": user, "password": TEST_PASSWORDS[user]})
    assert reply.status_code == 200, reply.text
    return {"Authorization": f"Bearer {reply.json()['token']}"}


def error(reply: Any, status: int, code: str) -> dict[str, Any]:
    assert reply.status_code == status, reply.text
    body = reply.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "field"}  # ADR-15
    assert body["error"]["code"] == code, body
    return body["error"]  # type: ignore[no-any-return]


@pytest.fixture
def pending(client: TestClient) -> tuple[TestClient, dict[str, str], dict[str, str], dict[str, Any]]:
    planner, approver = auth(client, "planner-1"), auth(client, "approver-1")
    reply = client.post("/scenarios", json=insulin_input(), headers=planner)
    assert reply.status_code == 201, reply.text
    return client, planner, approver, reply.json()


# --- Health and auth (FR-API-19, FR-AUTH-03 to FR-AUTH-07) -------------------------------------------------------------


def test_health_needs_no_session_and_holds_no_secrets(client: TestClient) -> None:
    body = client.get("/health").json()
    assert (body["status"], body["data_adapter"], body["analyzers"], body["auth_configured"], body["sap_genai_hub_enabled"]) \
        == ("ok", "simulated", ["transport_disruption"], True, False)
    assert body["dataset_version"] == "sim-network-v1" and body["versions"]["clock_conventions_version"] == "clock-v1"
    text = str(body)
    assert all(password not in text for password in TEST_PASSWORDS.values()) and "planner-1" not in text


def test_disabled_extraction_fails_honestly_and_scenario_submission_remains_available(client: TestClient) -> None:
    planner = auth(client, "planner-1")
    error(client.post("/intake/extract", headers=planner, json={"description": "A shipment delay"}),
          503, "LLM_UNAVAILABLE")
    submitted = client.post("/scenarios", json=insulin_input(), headers=planner)
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["decision"]["decision_id"] == "scn-insulin"


def test_invalid_model_output_and_unavailable_provider_have_distinct_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    class Reply:
        def __init__(self, body: object) -> None:
            self.body = json.dumps(body).encode()

        def __enter__(self) -> "Reply":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return self.body

    replies = [Reply({"data": [{"id": "local-model"}]}), Reply({"choices": [{"message": {"content": json.dumps({
        "suggested_type": "route_disruption", "suggested_subtype": "port_disruption", "facts": [],
    })}}]})]
    monkeypatch.setattr(llm_intake, "urlopen", lambda *_args, **_kwargs: replies.pop(0))
    orchestrator, _ = make()
    with TestClient(create_app(Settings(cors_origin=ORIGIN, llm_enabled=True), orchestrator=orchestrator)) as enabled_client:
        planner = auth(enabled_client, "planner-1")
        error(enabled_client.post("/intake/extract", headers=planner, json={"description": "A port strike"}),
              502, "LLM_INVALID_OUTPUT")

        def provider_rejected(request: Any, **_kwargs: object) -> Reply:
            if request.full_url.endswith("/models"):
                return Reply({"data": [{"id": "local-model"}]})
            raise HTTPError(request.full_url, 400, "Bad Request", None, BytesIO(b"private provider response"))

        monkeypatch.setattr(llm_intake, "urlopen", provider_rejected)
        provider_error = error(
            enabled_client.post("/intake/extract", headers=planner, json={"description": "A port strike"}),
            502, "LLM_PROVIDER_ERROR",
        )
        assert "HTTP 400" in provider_error["message"]
        assert "private provider response" not in provider_error["message"]

        def timeout(*_args: object, **_kwargs: object) -> None:
            raise TimeoutError

        monkeypatch.setattr(llm_intake, "urlopen", timeout)
        error(enabled_client.post("/intake/extract", headers=planner, json={"description": "A port strike"}),
              503, "LLM_UNAVAILABLE")


def test_extraction_then_confirmed_scenario_submission_uses_existing_clarification_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Reply:
        def __init__(self, body: object) -> None:
            self.body = json.dumps(body).encode()

        def __enter__(self) -> "Reply":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return self.body

    output = {
        "suggested_type": "transport_disruption", "suggested_subtype": "shipment_delay",
        "facts": [{"field_name": "delay_days", "value": 2, "unit": "day", "source_text": "delayed by 2 days"}],
    }
    replies = [Reply({"data": [{"id": "test-model"}]}),
               Reply({"choices": [{"message": {"content": json.dumps(output)}}]})]
    monkeypatch.setattr(llm_intake, "urlopen", lambda *_args, **_kwargs: replies.pop(0))
    orchestrator, _ = make()
    with TestClient(create_app(Settings(cors_origin=ORIGIN, llm_enabled=True), orchestrator=orchestrator)) as enabled_client:
        planner = auth(enabled_client, "planner-1")
        extracted = enabled_client.post("/intake/extract", headers=planner,
                                        json={"description": "The shipment is delayed by 2 days."})
        assert extracted.status_code == 200, extracted.text
        proposal = extracted.json()["facts"][0]
        assert proposal["source_text"] == "delayed by 2 days"
        submitted = enabled_client.post("/scenarios", headers=planner, json={
            "scenario_id": "chat-e2e", "description": "The shipment is delayed by 2 days.",
            "structured_facts": {"delay_days": {"value": proposal["value"], "unit": proposal["unit"]}},
        })
        assert submitted.status_code == 201, submitted.text
        view = submitted.json()
        assert view["decision"]["state"] == "NEEDS_CLARIFICATION"
        assert any(question["target"] == "type_confirmation" for question in view["questions"])
        clarified = enabled_client.post("/scenarios/chat-e2e/clarifications", headers=planner, json={
            "type_confirmation": {"scenario_type": "transport_disruption", "subtype": "shipment_delay"},
        })
        assert clarified.status_code == 200, clarified.text
        assert clarified.json()["decision"]["state"] == "NEEDS_CLARIFICATION"
        assert clarified.json()["missing_inputs"]


def test_login_me_logout(client: TestClient) -> None:
    headers = auth(client, "approver-1")
    assert client.get("/auth/me", headers=headers).json() == {"user_id": "approver-1", "role": "approver", "auth_mode": "demo"}
    assert client.post("/auth/logout", headers=headers).json() == {}
    error(client.get("/auth/me", headers=headers), 401, "UNAUTHENTICATED")


def test_login_failure_is_one_generic_401(client: TestClient) -> None:
    unknown = error(client.post("/auth/demo-login", json={"user_id": "x", "password": "y"}), 401, "UNAUTHENTICATED")
    wrong = error(client.post("/auth/demo-login", json={"user_id": "approver-1", "password": "y"}), 401, "UNAUTHENTICATED")
    assert unknown["message"] == wrong["message"]


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}])
def test_every_route_but_login_and_health_needs_a_session(client: TestClient, headers: dict[str, str]) -> None:
    error(client.get("/analyzers", headers=headers), 401, "UNAUTHENTICATED")
    error(client.post("/scenarios", json=insulin_input(), headers=headers), 401, "UNAUTHENTICATED")


def test_ec_auth_10_a_token_in_the_query_string_is_ignored(client: TestClient) -> None:
    token = auth(client, "planner-1")["Authorization"].split()[1]
    error(client.get(f"/analyzers?token={token}"), 401, "UNAUTHENTICATED")


# --- Intake through HTTP (AC-04, FR-SEN-14, FR-SEN-15, FR-API-20) --------------------------------------------------------


def test_ac_04_insulin_through_the_api(pending: Any) -> None:
    client, planner, _, view = pending
    decision = view["decision"]
    assert (decision["state"], decision["recommended_candidate_id"], decision["source"]) == (
        "PENDING_APPROVAL", "OPT-A", "trace_workflow")
    assert all(f["basis"] and f["source"] for f in view["facts"])  # FR-API-20
    dossier = client.get("/decisions/scn-insulin/dossier", headers=planner).json()
    assert dossier["dossier_version"] == decision["current_dossier_version"]
    claims = [c for s in dossier["sections"] for c in s["claims"]]
    assert claims and all(c["basis"] and c["source"] for c in claims)
    assert all(c["supporting_inputs"] for c in claims if c["basis"] == "derived")  # FR-API-20
    states = [(e["previous_state"], e["new_state"]) for e in client.get("/decisions/scn-insulin/audit", headers=planner).json()
              if e["action"] == "state.transitioned"]
    assert states[-1] == ("COMPLIANCE_CHECKED", "PENDING_APPROVAL")


def test_tf1_through_the_api_without_stating_the_shipment(client: TestClient) -> None:  # step 26: adapter facts
    planner = auth(client, "planner-1")
    view = client.post("/scenarios", json=tf1_input(shipment_quantity=None, packaging_profile=None), headers=planner).json()
    assert view["decision"]["recommended_candidate_id"] == "ALT-AIR"
    quantity = next(f for f in view["facts"] if f["name"] == "shipment_quantity")
    assert (quantity["source"], quantity["extraction_method"]) == ("simulated", "adapter")


def test_replay_conflict_and_open_decision(pending: Any) -> None:
    client, planner, _, _ = pending
    assert client.post("/scenarios", json=insulin_input(), headers=planner).status_code == 200  # FR-SEN-14 replay
    error(client.post("/scenarios", json=insulin_input(safety_stock=fact(900, "inventory_units")), headers=planner),
          409, "IDEMPOTENCY_CONFLICT")
    error(client.post("/scenarios", json=insulin_input(scenario_id="scn-2"), headers=planner), 409, "OPEN_DECISION_EXISTS")


def test_invalid_inputs_are_422_naming_the_field(client: TestClient) -> None:
    planner = auth(client, "planner-1")
    error(client.post("/scenarios", json={"scenario_id": "scn-x"}, headers=planner), 422, "SCENARIO_INPUT_EMPTY")
    bad = error(client.post("/scenarios", json=insulin_input(daily_demand=fact(-1, "inventory_units_per_day")),
                            headers=planner), 422, "FIELD_INVALID")
    assert "daily_demand" in (bad["field"] or "") + bad["message"]
    error(client.post("/scenarios", content=b"{not json", headers={**planner, "Content-Type": "application/json"}),
          422, "FIELD_INVALID")


def test_clarification_through_the_api(client: TestClient) -> None:
    planner = auth(client, "planner-1")
    view = client.post("/scenarios", json=insulin_input(daily_demand=None), headers=planner).json()
    assert view["decision"]["state"] == "NEEDS_CLARIFICATION"
    question = next(q for q in view["questions"] if q["target_ref"] == "daily_demand")
    answered = client.post("/scenarios/scn-insulin/clarifications", headers=planner, json={"answers": [
        {"question_id": question["question_id"], "form": "value", "value": 420, "unit": "inventory_units_per_day"}]})
    assert answered.json()["decision"]["state"] == "PENDING_APPROVAL"
    error(client.post("/scenarios/scn-insulin/clarifications", headers=planner, json={"answers": [
        {"question_id": "q-nope", "form": "value", "value": 1}]}), 409, "INVALID_TRANSITION")


def test_unknown_ids_are_404(client: TestClient) -> None:  # ADR-16 / P-42
    planner = auth(client, "planner-1")
    for path in ("/scenarios/nope", "/decisions/nope", "/decisions/nope/audit", "/runs/nope", "/workspaces/nope"):
        error(client.get(path, headers=planner), 404, "NOT_FOUND")
    error(client.post("/evidence/nope/verify", headers=planner), 404, "NOT_FOUND")
    error(client.get("/no/such/route", headers=planner), 404, "NOT_FOUND")


# --- Approval through HTTP (AC-05 to AC-09, AC-18, AC-25; P-43, C-07) ----------------------------------------------------


def test_approval_guards_and_statuses(pending: Any) -> None:
    client, planner, approver, view = pending
    version = view["decision"]["current_dossier_version"]
    path = "/decisions/scn-insulin/approve"
    error(client.post(path, json={"candidate_id": "OPT-A", "dossier_version": version}, headers=planner), 403, "FORBIDDEN")
    error(client.post(path, json={"candidate_id": "OPT-Z", "dossier_version": version}, headers=approver),
          422, "CANDIDATE_NOT_IN_DOSSIER")  # P-43
    error(client.post(path, json={"candidate_id": "OPT-A", "dossier_version": "0" * 64}, headers=approver),
          409, "STALE_DOSSIER_VERSION")  # EC-DOS-03
    error(client.post(path, json={"candidate_id": "OPT-B", "dossier_version": version}, headers=approver),
          422, "CANDIDATE_NOT_COMPLIANT")  # AC-05, C-07
    error(client.post("/decisions/scn-insulin/execute", headers=approver), 409, "INVALID_TRANSITION")  # AC-08
    approved = client.post(path, json={"candidate_id": "OPT-A", "dossier_version": version, "comment": "ok"}, headers=approver)
    assert approved.status_code == 200 and approved.json()["state"] == "APPROVED"  # AC-06
    entry = next(e for e in client.get("/decisions/scn-insulin/audit", headers=approver).json() if e["action"] == "approval.granted")
    assert entry["actor"] == "approver-1"  # AC-18
    executed = client.post("/decisions/scn-insulin/execute", headers=approver).json()
    assert (executed["state"], executed["execution"]["source"]) == ("EXECUTED_SIMULATED", "simulated")  # AC-07


def test_fr_auth_06_identity_in_the_body_is_refused(pending: Any) -> None:
    client, planner, _, view = pending
    body = {"candidate_id": "OPT-A", "dossier_version": view["decision"]["current_dossier_version"], "role": "approver",
            "approver_id": "approver-1"}
    error(client.post("/decisions/scn-insulin/approve", json=body, headers=planner), 422, "FIELD_INVALID")


def test_rejection_needs_a_reason(pending: Any) -> None:
    client, _, approver, _ = pending
    error(client.post("/decisions/scn-insulin/reject", json={"reason": " "}, headers=approver), 422, "FIELD_INVALID")
    assert client.post("/decisions/scn-insulin/reject", json={"reason": "cost"}, headers=approver).json()["state"] == "REJECTED"


# --- Workspace through HTTP (FR-WS-*, P-33, AC-25) -----------------------------------------------------------------------


def test_workspace_variants_edits_and_comparison(pending: Any) -> None:
    client, planner, approver, view = pending
    workspace = client.get("/workspaces/scn-insulin", headers=planner).json()
    baseline = workspace["workspace"]["baseline_variant_id"]
    assert any(c["control_id"] == "demand" and c["enabled"] for c in workspace["controls"])
    edit = {"edits": [{"input_name": "daily_demand", "value": 500, "unit": "inventory_units_per_day",
                       "as_assumption": False, "rationale": None, "evidence_ids": []}]}
    error(client.patch(f"/workspaces/scn-insulin/variants/{baseline}", json=edit, headers=planner), 409, "VARIANT_LOCKED")
    created = client.post("/workspaces/scn-insulin/variants", json={"source_variant_id": baseline, "name": "demand 500"},
                          headers=planner)
    assert created.status_code == 201
    vid = created.json()["variant"]["variant_id"]
    run = client.patch(f"/workspaces/scn-insulin/variants/{vid}", json=edit, headers=planner).json()
    assert run["outputs"]["recommended_candidate_id"] == "OPT-A" and "/dossier_version" in run["changed_outputs"]
    bad = {"edits": [{**edit["edits"][0], "value": -5}]}
    error(client.patch(f"/workspaces/scn-insulin/variants/{vid}", json=bad, headers=planner), 422, "FIELD_INVALID")
    assert client.get(f"/runs/{run['run_id']}", headers=planner).json()["run_id"] == run["run_id"]
    comparison = client.get(f"/workspaces/scn-insulin/compare?variants={baseline},{vid}", headers=planner).json()
    assert [d["input_name"] for d in comparison["input_differences"]] == ["daily_demand"]
    error(client.get(f"/workspaces/scn-insulin/compare?variants={vid}", headers=planner), 422, "FIELD_INVALID")
    old = view["decision"]["current_dossier_version"]
    switched = client.post("/decisions/scn-insulin/decision-variant", json={"variant_id": vid}, headers=planner).json()
    assert switched["current_dossier_version"] != old
    error(client.post("/decisions/scn-insulin/approve", json={"candidate_id": "OPT-A", "dossier_version": old},
                      headers=approver), 409, "STALE_DOSSIER_VERSION")  # AC-25
    reset = client.post(f"/workspaces/scn-insulin/variants/{vid}/reset", headers=planner).json()
    assert reset["outputs"] == client.get(f"/runs/{view['decision']['current_run_id']}", headers=planner).json()["outputs"]


def test_evidence_through_the_api(pending: Any) -> None:
    client, planner, _, _ = pending
    record = client.post("/scenarios/scn-insulin/evidence", headers=planner, json={
        "source_type": "carrier_advisory", "source_reference": "Memo", "locator": None,
        "locator_unavailable_reason": "printed", "published_at": None, "observed_at": None,
        "claims": [{"statement": "s", "field": None, "value": None, "unit": None}], "excerpt": None,
        "limitations": "single source", "supersedes": None})
    assert record.status_code == 201 and record.json()["verification_status"] == "unverified"
    verified = client.post(f"/evidence/{record.json()['evidence_id']}/verify", headers=planner).json()
    assert (verified["verification_status"], verified["verified_by"]) == ("human_verified", "planner-1")


def test_reference_endpoints_label_data_simulated(client: TestClient) -> None:
    planner = auth(client, "planner-1")
    (analyzer,) = client.get("/analyzers", headers=planner).json()
    assert analyzer["analyzer_id"] == "transport_disruption" and analyzer["control_catalog_definition"]
    network = client.get("/datasets/network", headers=planner).json()
    assert network["source"] == "simulated" and network["dataset_version"] == "sim-network-v1"
    assert all(r["source"] == "simulated" for r in network["route_profiles"] + network["nodes"])


def test_a_dossier_before_any_run_is_409(client: TestClient) -> None:
    planner = auth(client, "planner-1")
    raw = insulin_input()
    raw["declared_type"] = "other"
    del raw["declared_subtype"]
    assert client.post("/scenarios", json=raw, headers=planner).json()["decision"]["state"] == "COVERAGE_UNAVAILABLE"
    error(client.get("/decisions/scn-insulin/dossier", headers=planner), 409, "DOSSIER_NOT_AVAILABLE")
    assert client.post("/scenarios/scn-insulin/withdraw", json={"reason": "out of scope"},
                       headers=planner).json()["decision"]["state"] == "WITHDRAWN"


# --- Failures (FR-AUD-04; Technical Design §13.1) --------------------------------------------------------------------------


def test_an_internal_failure_is_a_generic_500(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    planner = auth(client, "planner-1")

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("secret detail /path/to/file")

    monkeypatch.setattr(client.app.state.orchestrator, "list_analyzers", boom)  # type: ignore[attr-defined]
    with TestClient(client.app, raise_server_exceptions=False) as quiet:
        body = error(quiet.get("/analyzers", headers=planner), 500, "INTERNAL_ERROR")
    assert "secret" not in body["message"] and "Traceback" not in body["message"]


def test_an_audit_failure_is_500_and_saves_nothing(pending: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, approver, view = pending

    def broken(tx: Any, entry: Any) -> None:
        raise OSError("disk full (injected)")

    monkeypatch.setattr(repo, "insert_audit", broken)
    error(client.post("/decisions/scn-insulin/approve", headers=approver, json={
        "candidate_id": "OPT-A", "dossier_version": view["decision"]["current_dossier_version"]}), 500, "AUDIT_WRITE_FAILED")
    monkeypatch.undo()
    assert client.get("/decisions/scn-insulin", headers=approver).json()["state"] == "PENDING_APPROVAL"


# --- CORS (FR-AUTH-10) ---------------------------------------------------------------------------------------------------


def test_cors_allows_only_the_configured_origin(client: TestClient) -> None:
    preflight = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "Authorization"}
    allowed = client.options("/scenarios", headers={"Origin": ORIGIN, **preflight})
    assert allowed.headers.get("access-control-allow-origin") == ORIGIN
    other = client.options("/scenarios", headers={"Origin": "http://evil.example", **preflight})
    assert "access-control-allow-origin" not in other.headers


# --- Review probes (2026-11-01) ------------------------------------------------------------------------------------------


def test_comparison_is_scoped_to_its_workspace(pending: Any) -> None:
    client, planner, _, _ = pending
    baseline = client.get("/workspaces/scn-insulin", headers=planner).json()["workspace"]["baseline_variant_id"]
    vid = client.post("/workspaces/scn-insulin/variants", json={"source_variant_id": baseline, "name": "v"},
                      headers=planner).json()["variant"]["variant_id"]
    error(client.get(f"/workspaces/nope/compare?variants={baseline},{vid}", headers=planner), 404, "NOT_FOUND")
    other = client.post("/scenarios", json=insulin_input(scenario_id="scn-2", shipment="SHIP-2"), headers=planner).json()
    foreign = other["decision"]["decision_variant_id"]
    error(client.get(f"/workspaces/scn-insulin/compare?variants={baseline},{foreign}", headers=planner), 422, "FIELD_INVALID")


@pytest.mark.parametrize(("method", "path", "body", "status", "code", "field"), [
    ("post", "/scenarios", [1, 2], 422, "FIELD_INVALID", None),
    ("post", "/decisions/scn-insulin/approve", {}, 422, "FIELD_INVALID", "candidate_id"),
    ("post", "/scenarios/scn-insulin/withdraw", {}, 422, "FIELD_INVALID", "reason"),
    ("get", "/workspaces/scn-insulin/compare", None, 422, "FIELD_INVALID", "variants"),
    ("delete", "/decisions/scn-insulin", None, 405, "METHOD_NOT_ALLOWED", None),
])
def test_malformed_requests_use_the_error_body(pending: Any, method: str, path: str, body: Any, status: int, code: str,
                                               field: str | None) -> None:
    client, planner, approver, _ = pending
    kwargs: dict[str, Any] = {"headers": approver if "approve" in path else planner}
    if body is not None:
        kwargs["json"] = body
    assert error(getattr(client, method)(path, **kwargs), status, code)["field"] == field


def test_a_workspace_edit_clashing_candidate_ids_is_cid_1(pending: Any) -> None:
    import copy

    from tests.regression.supply_pipeline import insulin_option_data

    client, planner, _, _ = pending
    baseline = client.get("/workspaces/scn-insulin", headers=planner).json()["workspace"]["baseline_variant_id"]
    vid = client.post("/workspaces/scn-insulin/variants", json={"source_variant_id": baseline, "name": "v"},
                      headers=planner).json()["variant"]["variant_id"]
    edit = {"edits": [{"input_name": "candidate_options", "value": copy.deepcopy(insulin_option_data()) * 2, "unit": None,
                       "as_assumption": False, "rationale": None, "evidence_ids": []}]}
    error(client.patch(f"/workspaces/scn-insulin/variants/{vid}", json=edit, headers=planner), 422, "CANDIDATE_ID_CONFLICT")
