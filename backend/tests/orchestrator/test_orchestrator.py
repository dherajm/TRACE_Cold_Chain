"""M9 Decision Orchestrator: pipeline, state machine, approval guards, execution, audit, persistence, demo auth.

AC-04 to AC-09, AC-18, AC-23 (PENDING_APPROVAL part), AC-25, EC-DOS-03, EC-WS-07; FR-ORC-01 to FR-ORC-09,
FR-AUD-01 to FR-AUD-05, FR-AUTH-03 to FR-AUTH-08, FR-SEN-14, FR-SEN-15; owner decisions 2026-11-01 (ADR-05 to
ADR-08, ADR-22 / P-41, ADR-31, ADR-32, P-44).
"""

import sqlite3
from datetime import timedelta
from typing import Any

import pytest

from app.models.common import DecisionState as S
from app.models.workspace import InputEdit, Run
from app.orchestrator import state_machine
from app.orchestrator.orchestrator import DecisionOrchestrator, DomainError
from app.orchestrator.persistence import repositories as repo
from tests.orchestrator.harness import fact, insulin_input, login, make, tf1_input


def pending_insulin() -> tuple[DecisionOrchestrator, str, str, Any]:
    o, clock = make()
    planner, approver = login(o, "planner-1"), login(o, "approver-1")
    record = o.submit_scenario(planner, insulin_input())
    assert record.state == S.PENDING_APPROVAL
    return o, planner, approver, clock


def refused(call: Any, code: str) -> DomainError:
    with pytest.raises(DomainError) as caught:
        call()
    assert caught.value.error.code == code, caught.value.error
    return caught.value


def actions(o: DecisionOrchestrator, token: str, decision_id: str = "scn-insulin") -> list[str]:
    return [e.action for e in o.get_audit(token, decision_id)]


# --- AC-04: the pipeline to PENDING_APPROVAL ------------------------------------------------------------------------


def test_ac_04_insulin_reaches_pending_approval_with_opt_a_and_a_valid_dossier() -> None:
    o, planner, _, _ = pending_insulin()
    record = o.get_decision(planner, "scn-insulin")
    assert (record.recommended_candidate_id, record.analyzer.analyzer_id) == ("OPT-A", "transport_disruption")  # type: ignore[union-attr]
    dossier = o.get_dossier(planner, "scn-insulin")
    assert dossier.dossier_version == record.current_dossier_version
    assert dossier.sections[3].content["transport_note"] == "Not available: no route plan in this scenario"
    transitions = [(e.previous_state, e.new_state) for e in o.get_audit(planner, "scn-insulin") if e.action == "state.transitioned"]
    assert transitions == [(S.RECEIVED, S.DETECTED), (S.DETECTED, S.ASSESSED), (S.ASSESSED, S.OPTIONS_GENERATED),
                           (S.OPTIONS_GENERATED, S.COMPLIANCE_CHECKED), (S.COMPLIANCE_CHECKED, S.PENDING_APPROVAL)]
    section_10 = dossier.sections[9]  # D6: rendered from the audit log when read
    assert section_10.available and [r["audit_id"] for r in section_10.content["entries"]] == sorted(  # type: ignore[index]
        r["audit_id"] for r in section_10.content["entries"])  # type: ignore[index]


def test_tf1_reaches_pending_approval_with_alt_air() -> None:
    o, _ = make()
    planner = login(o, "planner-1")
    record = o.submit_scenario(planner, tf1_input())
    assert (record.state, record.recommended_candidate_id) == (S.PENDING_APPROVAL, "ALT-AIR")


def test_ac_23_an_invalid_dossier_never_reaches_pending_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.dossier.validator import DossierValidation, DossierValidationError as DossierError
    import app.orchestrator.pipeline as pipeline

    invalid = DossierValidation(valid=False, errors=[DossierError(code="missing_basis", section=3, claim_id=None,
                                                                  message="test-injected")])
    monkeypatch.setattr(pipeline, "validate_dossier", lambda *a, **k: invalid)
    o, _ = make()
    planner = login(o, "planner-1")
    record = o.submit_scenario(planner, insulin_input())
    assert record.state == S.DETECTED and record.current_run_id is None
    assert "run.rejected" in actions(o, planner)
    withdrawn = o.withdraw(planner, "scn-insulin", "no valid run is possible")  # P-41: a stuck decision can exit
    assert withdrawn.state == S.WITHDRAWN


# --- Intake guards (FR-SEN-14, FR-SEN-15) ---------------------------------------------------------------------------


def test_fr_sen_14_idempotent_resubmission_and_conflict() -> None:
    o, planner, _, _ = pending_insulin()
    assert o.submit_scenario(planner, insulin_input()).current_run_id == o.get_decision(planner, "scn-insulin").current_run_id
    refused(lambda: o.submit_scenario(planner, insulin_input(daily_demand=fact(500, "inventory_units_per_day"))),
            "IDEMPOTENCY_CONFLICT")


def test_fr_sen_15_one_open_decision_per_shipment() -> None:
    o, planner, _, _ = pending_insulin()
    refused(lambda: o.submit_scenario(planner, insulin_input(scenario_id="scn-other")), "OPEN_DECISION_EXISTS")
    assert o.submit_scenario(planner, insulin_input(scenario_id="scn-other", shipment="SHIP-INS-2")).state == S.PENDING_APPROVAL


def test_an_invalid_input_is_refused_and_audited_without_a_decision() -> None:
    o, _ = make()
    planner = login(o, "planner-1")
    refused(lambda: o.submit_scenario(planner, {"scenario_id": "scn-x"}), "SCENARIO_INPUT_EMPTY")
    assert repo.load_decision(o.db.read(), "scn-x") is None
    assert [e.action for e in repo.load_audit(o.db.read()) if e.action == "scenario.input_rejected"]


def test_missing_input_needs_clarification_then_routes() -> None:
    o, _ = make()
    planner = login(o, "planner-1")
    record = o.submit_scenario(planner, insulin_input(daily_demand=None))
    assert record.state == S.NEEDS_CLARIFICATION
    scenario = o._scenario("scn-insulin")
    (question,) = [q for q in scenario.clarification_questions if q.target_ref == "daily_demand"]
    answered = o.submit_clarifications(planner, "scn-insulin", answers=[
        {"question_id": question.question_id, "form": "value", "value": 420, "unit": "inventory_units_per_day"}])
    assert (answered.state, answered.recommended_candidate_id) == (S.PENDING_APPROVAL, "OPT-A")
    assert ("state.transitioned", S.NEEDS_CLARIFICATION, S.RECEIVED) in [
        (e.action, e.previous_state, e.new_state) for e in o.get_audit(planner, "scn-insulin")]


# --- Approval guards (FR-ORC-04, contracts §11.6) -------------------------------------------------------------------


def test_ac_05_approving_a_non_compliant_candidate_is_refused_and_audited() -> None:
    o, _, approver, _ = pending_insulin()
    version = o.get_decision(approver, "scn-insulin").current_dossier_version
    refused(lambda: o.approve(approver, "scn-insulin", candidate_id="OPT-B", dossier_version=version or ""),
            "CANDIDATE_NOT_COMPLIANT")
    assert o.get_decision(approver, "scn-insulin").state == S.PENDING_APPROVAL
    assert actions(o, approver)[-1] == "approval.refused"


def test_ac_06_approval_records_the_approver_candidate_and_version() -> None:
    o, _, approver, _ = pending_insulin()
    version = o.get_decision(approver, "scn-insulin").current_dossier_version or ""
    record = o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version=version, comment="Use stock transfer")
    assert record.state == S.APPROVED and record.approval.candidate_id == "OPT-A"  # type: ignore[union-attr]
    entry = next(e for e in o.get_audit(approver, "scn-insulin") if e.audit_id == record.approval.audit_id)  # type: ignore[union-attr]
    assert (entry.actor, entry.action, entry.dossier_version, entry.source) == ("approver-1", "approval.granted", version,
                                                                               "user_input")
    assert "OPT-A" in entry.input_summary and "Use stock transfer" in entry.input_summary


def test_ac_07_execution_is_simulated() -> None:
    o, _, approver, _ = pending_insulin()
    version = o.get_decision(approver, "scn-insulin").current_dossier_version or ""
    o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version=version)
    record = o.execute(approver, "scn-insulin")  # the test suite blocks every network connection (conftest)
    assert record.state == S.EXECUTED_SIMULATED and record.execution.source == "simulated"  # type: ignore[union-attr]
    assert o.get_audit(approver, "scn-insulin")[-1].source == "simulated"


def test_ac_08_executing_a_pending_decision_is_an_invalid_transition() -> None:
    o, _, approver, _ = pending_insulin()
    refused(lambda: o.execute(approver, "scn-insulin"), "INVALID_TRANSITION")
    assert o.get_decision(approver, "scn-insulin").state == S.PENDING_APPROVAL


@pytest.mark.parametrize("call", ["approve", "reject", "execute"])
def test_ac_09_ac_18_a_planner_cannot_approve_reject_or_execute(call: str) -> None:
    o, planner, _, _ = pending_insulin()
    version = o.get_decision(planner, "scn-insulin").current_dossier_version or ""
    calls = {"approve": lambda: o.approve(planner, "scn-insulin", candidate_id="OPT-A", dossier_version=version),
             "reject": lambda: o.reject(planner, "scn-insulin", "no"), "execute": lambda: o.execute(planner, "scn-insulin")}
    error = refused(calls[call], "FORBIDDEN")
    assert error.status == 403 and o.get_decision(planner, "scn-insulin").state == S.PENDING_APPROVAL
    last = o.get_audit(planner, "scn-insulin")[-1]
    assert (last.actor, last.action) == ("planner-1", "approval.refused")


def test_guard_order_candidate_not_in_dossier_then_stale_version() -> None:
    o, _, approver, _ = pending_insulin()
    version = o.get_decision(approver, "scn-insulin").current_dossier_version or ""
    refused(lambda: o.approve(approver, "scn-insulin", candidate_id="OPT-Z", dossier_version="0" * 64), "CANDIDATE_NOT_IN_DOSSIER")
    refused(lambda: o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version="0" * 64), "STALE_DOSSIER_VERSION")
    assert o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version=version).state == S.APPROVED


def test_rejection_needs_a_reason_and_records_it() -> None:
    o, _, approver, _ = pending_insulin()
    refused(lambda: o.reject(approver, "scn-insulin", " "), "FIELD_INVALID")
    record = o.reject(approver, "scn-insulin", "cost too high")
    assert record.state == S.REJECTED and record.rejection is not None
    refused(lambda: o.execute(approver, "scn-insulin"), "INVALID_TRANSITION")


# --- AC-25, EC-DOS-03, EC-WS-07: a changed dossier makes an old version stale -------------------------------------------


def test_ec_ws_07_ac_25_editing_the_decision_variant_makes_the_old_version_stale() -> None:
    o, planner, approver, _ = pending_insulin()
    old = o.get_decision(planner, "scn-insulin").current_dossier_version or ""
    workspace, variants, _ = o.get_workspace(planner, "scn-insulin")
    run = o.create_variant(planner, "scn-insulin", variants[0].variant_id, "evidence-backed demand")
    evidence = o.add_evidence(planner, "scn-insulin", {
        "source_type": "carrier_advisory", "source_reference": "Demand memo", "locator": None,
        "locator_unavailable_reason": "printed memo", "published_at": None, "observed_at": None,
        "claims": [{"statement": "demand is 420", "field": "daily_demand", "value": 420, "unit": "inventory_units_per_day"}],
        "excerpt": None, "limitations": "single source", "supersedes": None})
    edited = o.edit_variant(planner, "scn-insulin", run.variant_id, [InputEdit(
        input_name="daily_demand", value=420, unit="inventory_units_per_day", as_assumption=False, rationale=None,
        evidence_ids=[evidence.evidence_id])])
    switched = o.set_decision_variant(planner, "scn-insulin", run.variant_id)  # ADR-32: any role, audited
    assert switched.current_run_id == edited.run_id and switched.current_dossier_version != old
    refused(lambda: o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version=old), "STALE_DOSSIER_VERSION")
    unverified = switched.current_dossier_version
    after = o.verify_evidence(planner, "scn-insulin", evidence.evidence_id)  # FR-EVD-07: the decision variant re-runs
    assert after.current_dossier_version not in (unverified, old)
    current_run = o.get_run(planner, after.current_run_id or "")
    demand = next(f for f in current_run.effective_input_snapshot.facts if f.name == "daily_demand")
    assert demand.basis == "verified_evidence"
    refused(lambda: o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version=unverified or ""),
            "STALE_DOSSIER_VERSION")  # AC-25
    assert o.approve(approver, "scn-insulin", candidate_id="OPT-A",
                     dossier_version=after.current_dossier_version or "").state == S.APPROVED


def test_runs_of_other_variants_never_change_the_decisions_dossier() -> None:  # FR-WS-10, EC-WS-06
    o, planner, _, _ = pending_insulin()
    before = o.get_decision(planner, "scn-insulin").current_dossier_version
    _, variants, _ = o.get_workspace(planner, "scn-insulin")
    v = o.create_variant(planner, "scn-insulin", variants[0].variant_id, "demand 500")
    run = o.edit_variant(planner, "scn-insulin", v.variant_id, [InputEdit(
        input_name="daily_demand", value=500, unit="inventory_units_per_day", as_assumption=False, rationale=None,
        evidence_ids=[])])
    assert isinstance(run, Run) and run.dossier_version != before
    assert o.get_decision(planner, "scn-insulin").current_dossier_version == before
    view = o.compare_variants(planner, "scn-insulin", [variants[0].variant_id, v.variant_id])
    assert [d.input_name for d in view.input_differences] == ["daily_demand"]


def test_an_invalid_edit_is_refused_audited_and_changes_nothing() -> None:
    o, planner, _, _ = pending_insulin()
    _, variants, _ = o.get_workspace(planner, "scn-insulin")
    refused(lambda: o.edit_variant(planner, "scn-insulin", variants[0].variant_id, [InputEdit(
        input_name="daily_demand", value=500, unit="inventory_units_per_day", as_assumption=False, rationale=None,
        evidence_ids=[])]), "VARIANT_LOCKED")  # P-33: the baseline is immutable
    assert actions(o, planner)[-1] == "variant.edit_rejected"


# --- State machine (FR-ORC-02) ----------------------------------------------------------------------------------------


def test_every_transition_outside_the_table_is_refused() -> None:
    allowed = {pair for pair in state_machine.ALLOWED_TRANSITIONS}
    for current in S:
        for target in S:
            assert state_machine.allowed(current, target) == ((current, target) in allowed)
    assert (S.PENDING_APPROVAL, S.WITHDRAWN) not in allowed and (S.DETECTED, S.WITHDRAWN) in allowed  # P-41
    assert (S.APPROVED, S.REJECTED) not in allowed and (S.EXECUTED_SIMULATED, S.APPROVED) not in allowed


def test_withdrawing_a_pending_decision_is_refused_and_audited() -> None:
    o, planner, _, _ = pending_insulin()
    refused(lambda: o.withdraw(planner, "scn-insulin", "changed my mind"), "INVALID_TRANSITION")
    assert actions(o, planner)[-1] == "state.transition_refused"


# --- Audit log (FR-AUD-01 to FR-AUD-05) and persistence (ADR-05 to ADR-07) ---------------------------------------------


@pytest.mark.parametrize("statement", ["UPDATE audit_entries SET action = 'x'", "DELETE FROM audit_entries",
                                       "UPDATE runs SET dossier_version = 'x'", "DELETE FROM runs",
                                       "UPDATE variants SET variant_json = '{}' WHERE is_baseline = 1"])
def test_history_is_immutable(statement: str) -> None:
    o, _, _, _ = pending_insulin()
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        o.db.read().execute(statement)


def test_fr_aud_04_an_audit_failure_saves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    o, _, approver, _ = pending_insulin()
    version = o.get_decision(approver, "scn-insulin").current_dossier_version or ""
    before = len(o.get_audit(approver, "scn-insulin"))

    def broken(tx: Any, entry: Any) -> None:
        raise sqlite3.OperationalError("disk full (injected)")

    monkeypatch.setattr(repo, "insert_audit", broken)
    error = refused(lambda: o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version=version),
                    "AUDIT_WRITE_FAILED")
    assert error.status == 500
    monkeypatch.undo()
    assert o.get_decision(approver, "scn-insulin").state == S.PENDING_APPROVAL
    assert len(o.get_audit(approver, "scn-insulin")) == before
    assert o.db.read().execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0


def test_fr_aud_05_audit_summaries_never_hold_secrets() -> None:
    o, _ = make()
    o.login("approver-1", "test-approver-pass")
    with pytest.raises(DomainError):
        o.login("approver-1", "wrong")
    text = " ".join(e.model_dump_json() for e in repo.load_audit(o.db.read()))
    assert "test-approver-pass" not in text and "wrong" not in text


def test_a_concurrent_modification_is_detected() -> None:
    o, _, _, _ = pending_insulin()
    record, version = repo.load_decision(o.db.read(), "scn-insulin")  # type: ignore[misc]
    with o.db.transaction() as tx:
        repo.update_decision_guarded(tx, record, expected_state=record["state"], expected_row_version=version, now="t")
    with pytest.raises(repo.ConcurrentModification), o.db.transaction() as tx:
        repo.update_decision_guarded(tx, record, expected_state=record["state"], expected_row_version=version, now="t")


# --- Demo authentication (FR-AUTH-03 to FR-AUTH-08) -------------------------------------------------------------------


def test_login_failures_are_generic_and_audited() -> None:
    o, _ = make()
    unknown = refused(lambda: o.login("nobody", "x"), "UNAUTHENTICATED")
    wrong = refused(lambda: o.login("approver-1", "x"), "UNAUTHENTICATED")
    assert unknown.error.message == wrong.error.message and unknown.status == 401
    assert [e.action for e in repo.load_audit(o.db.read())] == ["auth.login_failed", "auth.login_failed"]


def test_sessions_expire_after_8_hours_and_logout_ends_them() -> None:
    o, clock = make()
    token = login(o, "planner-1")
    assert o.get_audit(token, "none") == []
    o.logout(token)
    refused(lambda: o.get_audit(token, "none"), "UNAUTHENTICATED")
    token = login(o, "planner-1")
    clock.now += timedelta(hours=8)
    refused(lambda: o.get_audit(token, "none"), "UNAUTHENTICATED")


def test_no_configured_users_means_no_one_can_sign_in() -> None:
    from app.auth.users import load_users

    assert load_users({"TRACE_DEMO_USERS": "a:approver"}) == {}  # no password set
    assert load_users({"TRACE_DEMO_USERS": "a:admin", "TRACE_DEMO_PASSWORD_A": "p"}) == {}  # unknown role
    assert "s3cret-test-value" not in repr(load_users({"TRACE_DEMO_USERS": "a:approver",
                                                       "TRACE_DEMO_PASSWORD_A": "s3cret-test-value"}))


def test_client_supplied_identity_is_ignored() -> None:  # FR-AUTH-06: actor and role come only from the session
    o, planner, _, _ = pending_insulin()
    refused(lambda: o.approve(planner, "scn-insulin", candidate_id="OPT-A", dossier_version="x"), "FORBIDDEN")
    refused(lambda: o.approve(None, "scn-insulin", candidate_id="OPT-A", dossier_version="x"), "UNAUTHENTICATED")


# --- Review probes (2026-11-01) ---------------------------------------------------------------------------------------

EVIDENCE = {"source_type": "carrier_advisory", "source_reference": "Memo", "locator": None,
            "locator_unavailable_reason": "printed", "published_at": None, "observed_at": None,
            "claims": [{"statement": "s", "field": None, "value": None, "unit": None}], "excerpt": None,
            "limitations": "single source", "supersedes": None}


def test_evidence_on_an_unknown_decision_is_not_found() -> None:
    o, _ = make()
    planner = login(o, "planner-1")
    assert refused(lambda: o.add_evidence(planner, "nope", EVIDENCE), "NOT_FOUND").status == 404
    refused(lambda: o.verify_evidence(planner, "nope", "ev-1"), "NOT_FOUND")


def test_two_racing_approvals_one_wins() -> None:  # FR-ORC-09, EC-ORC-06
    import threading

    o, _, approver, _ = pending_insulin()
    version = o.get_decision(approver, "scn-insulin").current_dossier_version or ""
    outcomes: list[str] = []

    def approve() -> None:
        try:
            outcomes.append(o.approve(approver, "scn-insulin", candidate_id="OPT-A", dossier_version=version).state)
        except DomainError as error:
            outcomes.append(error.error.code)

    threads = [threading.Thread(target=approve) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcomes) == ["APPROVED", "INVALID_TRANSITION"]
    assert [e.action for e in o.get_audit(approver, "scn-insulin")].count("approval.granted") == 1


def test_an_undeclared_type_is_confirmed_then_routed() -> None:
    o, _ = make()
    planner = login(o, "planner-1")
    raw = insulin_input()
    del raw["declared_type"], raw["declared_subtype"]
    raw["description"] = "shipment delayed"
    assert o.submit_scenario(planner, raw).state == S.NEEDS_CLARIFICATION
    record = o.submit_clarifications(planner, "scn-insulin", type_confirmation={"scenario_type": "transport_disruption",
                                                                                "subtype": "shipment_delay"})
    assert (record.state, record.recommended_candidate_id) == (S.PENDING_APPROVAL, "OPT-A")


def test_coverage_unavailable_can_be_withdrawn() -> None:
    o, _ = make()
    planner = login(o, "planner-1")
    raw = insulin_input()
    raw["declared_type"] = "other"
    del raw["declared_subtype"]
    assert o.submit_scenario(planner, raw).state == S.COVERAGE_UNAVAILABLE
    refused(lambda: o.get_dossier(planner, "scn-insulin"), "NOT_FOUND")
    assert o.withdraw(planner, "scn-insulin", "out of scope").state == S.WITHDRAWN
    refused(lambda: o.edit_variant(planner, "scn-insulin", "x", []), "INVALID_TRANSITION")


def test_a_decision_without_candidates_cannot_be_approved_but_can_be_rejected() -> None:  # EC-REC-01
    o, _ = make()
    planner, approver = login(o, "planner-1"), login(o, "approver-1")
    record = o.submit_scenario(planner, insulin_input(candidate_options=fact([])))
    assert (record.state, record.recommended_candidate_id) == (S.PENDING_APPROVAL, None)
    refused(lambda: o.approve(approver, "scn-insulin", candidate_id="OPT-A",
                              dossier_version=record.current_dossier_version or ""), "CANDIDATE_NOT_IN_DOSSIER")
    assert o.reject(approver, "scn-insulin", "no option is available").state == S.REJECTED
