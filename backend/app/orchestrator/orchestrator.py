"""Decision Orchestrator use cases (AGENT_CONTRACTS.md §11; spec §6.1, §7.8; FR-ORC-01 to FR-ORC-11; M9).

Every public method is one use case: it reads the session (actor and role come
only from it, FR-AUTH-06), checks guards, runs pure components outside the
write transaction, then commits every write and its audit entries together
(ADR-06). A refusal changes nothing and is audited in its own transaction; an
audit write failure aborts the use case (`AUDIT_WRITE_FAILED`, FR-AUD-04).

Approval guards are checked in contracts order (§11.6): session, approver role,
`PENDING_APPROVAL`, candidate in the current dossier, current `dossier_version`
(EC-DOS-03), fresh compliance re-evaluation, acknowledgements, guarded update.
No auto, timeout, bulk, or system approval exists (FR-ORC-08). Execution is
simulated and calls nothing outside the system (FR-ORC-07).

Owner decisions 2026-11-01: SQLite persistence and audit in one database
(ADR-05 to ADR-07); withdrawal from `DETECTED` to `COMPLIANCE_CHECKED` (P-41);
append-only verification events (ADR-31); any role may change the decision
variant, audited (ADR-32); TD §13.3 audit actions (P-44); non-decision variants
take a new evidence basis at their next run (ADR-23); one worker with locks
(ADR-08). Status codes follow P-43's recommendation (409, 422, 422).
"""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from app.adapters.simulated import SimulatedDataAdapter
from app.analyzers.base import _schema_ref
from app.analyzers.transport_disruption.controls import CATALOG, control_catalog
from app.analyzers.transport_disruption.inputs import RunInputsInvalid
from app.analyzers.transport_disruption.run import TransportRunError
from app.analyzers.transport_disruption.schema import INPUT_SCHEMA
from app.auth.sessions import SessionStore
from app.auth.users import DemoUser, check_password
from app.compliance.framework import ComplianceContractViolated, RulePackUnavailable
from app.dossier.builder import with_audit_history
from app.engines.ttce.estimate import TtcePreconditionViolated
from app.evidence.basis import _compute_basis, _superseded_ids
from app.evidence.boundary import to_evidence_record
from app.evidence.validation import _effective, _EvidenceRecord, _validate_new, _validate_verification, _VerificationEvent
from app.interpreter.answers import _Answer, _apply_answers, _TypeConfirmation
from app.interpreter.boundary import to_fact
from app.interpreter.intake import _IntakeContext, _interpret, _InterpretResult
from app.interpreter.keywords import _KeywordTable
from app.llm.intake import (
    IntakeInputError, IntakeInvalidOutput, IntakeProviderError, IntakeProviderUnavailable, extract_intake,
)
from app.models.audit import AuditEntry
from app.models.common import Basis, Confirmation, DecisionState, ExtractionMethod, Id, Role, ScenarioType, Source, changed
from app.models.compliance import RulePackConfig
from app.models.decision import AnalyzerRef, Approval, AuditPointer, DecisionRecord, Execution
from app.models.dossier_document import Dossier, DossierBlocked
from app.models.errors import ContractError, status_of
from app.models.evidence import EvidenceRecord
from app.models.reference import DataRequest
from app.models.routing import EvaluatedControl
from app.models.scenario import _Fact, _Scenario
from app.models.workspace import ComparisonView, EffectiveInputs, InputEdit, Run, Variant, Workspace, effective_inputs
from app.orchestrator import state_machine
from app.orchestrator.codec import dumps_scenario, loads_scenario
from app.orchestrator.locks import LockRegistry
from app.orchestrator.persistence import repositories as repo
from app.orchestrator.persistence.database import Database
from app.orchestrator.pipeline import PipelineResult, run_pipeline
from app.orchestrator.versions import run_versions
from app.router.registry import _AnalyzerRegistry
from app.router.routing import _route
from app.workspace.compare import compare
from app.workspace.edits import resolve_effective_inputs, validate_edits
from app.workspace.runs import make_run
from app.workspace.variants import create_variant, create_workspace, reset_variant

S = DecisionState
ALL_DATA = [DataRequest(entity_type=t, ids=None) for t in  # type: ignore[arg-type]
            ("carrier", "climate_profile", "node", "route_profile", "segment", "shipment", "tcu")]
ADAPTER = "simulated_data_adapter"
RUN_FAILURES = (RunInputsInvalid, TransportRunError, TtcePreconditionViolated, ComplianceContractViolated, DossierBlocked)


class DomainError(Exception):
    """A use-case refusal: a contract error and its HTTP status (Technical Design §13.2; status codes P-43)."""

    def __init__(self, code: str, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.error = ContractError(code=code, field=field, message=message)
        self.status = status_of(code)


@dataclass(frozen=True)
class ExecutionContext:
    actor_id: str
    actor_role: Role
    now: str


def input_hash(raw: Any) -> str:
    return hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


class DecisionOrchestrator:
    def __init__(self, *, db: Database, adapter: SimulatedDataAdapter, registry: _AnalyzerRegistry,
                 rule_pack: RulePackConfig, keyword_table: _KeywordTable, users: Mapping[str, DemoUser],
                 sessions: SessionStore, clock: Callable[[], datetime], ids: Callable[[], str]) -> None:
        self.db, self.adapter, self.registry, self.rule_pack = db, adapter, registry, rule_pack
        self.keyword_table, self.users, self.sessions, self.clock, self.ids = keyword_table, users, sessions, clock, ids
        self.locks = LockRegistry()
        self.schemas = tuple(_schema_ref(a) for a in registry.analyzers)

    # --- Audit ------------------------------------------------------------------------------------------------------

    def _now(self) -> str:
        return self.clock().isoformat()

    def _audit(self, tx: Any, *, decision_id: str | None, actor: str, action: str, source: Source,
               previous: S | None = None, new: S | None = None, inputs: str = "", outputs: str = "",
               run: Run | None = None, variant_id: str | None = None, dossier_version: str | None = None) -> int:
        entry = AuditEntry(
            audit_id=repo.next_audit_id(tx), timestamp=self._now(), decision_id=decision_id, actor=actor, action=action,
            previous_state=previous, new_state=new, input_summary=inputs[:300], output_summary=outputs[:300],
            rule_set_version=self.rule_pack.rule_set_version if run is not None else None,
            analyzer_id=run.versions.analyzer_id if run is not None else None,
            analyzer_version=run.versions.analyzer_version if run is not None else None,
            variant_id=run.variant_id if run is not None else variant_id, run_id=run.run_id if run is not None else None,
            dossier_version=run.dossier_version if run is not None else dossier_version, source=source,
            authoritative=None, model_name=None)
        try:
            repo.insert_audit(tx, entry)
        except Exception as exc:  # FR-AUD-04: the use case aborts and nothing commits
            raise DomainError("AUDIT_WRITE_FAILED", "the audit entry could not be written; nothing was saved") from exc
        return entry.audit_id

    def _refuse(self, code: str, message: str, *, decision_id: str | None, actor: str, action: str,
                state: S | None = None, field: str | None = None) -> DomainError:
        """Audit a refusal in its own transaction (nothing else changes) and return the error to raise."""
        with self.db.transaction() as tx:
            self._audit(tx, decision_id=decision_id, actor=actor, action=action, source=Source.USER_INPUT,
                        previous=state, inputs=code, outputs=message)
        return DomainError(code, message, field)

    # --- Authentication (FR-AUTH-03 to FR-AUTH-08) ---------------------------------------------------------------------

    def login(self, user_id: str, password: str) -> tuple[str, str, Role]:
        user = check_password(self.users, user_id, password)
        with self.db.transaction() as tx:
            self._audit(tx, decision_id=None, actor=user.user_id if user else "anonymous",
                        action="auth.login_succeeded" if user else "auth.login_failed", source=Source.USER_INPUT,
                        inputs="demo login")
        if user is None:
            raise DomainError("UNAUTHENTICATED", "sign-in failed")  # generic: never says which part was wrong
        return self.sessions.create(user.user_id, user.role, self.clock()), user.user_id, user.role

    def logout(self, token: str) -> None:
        session = self.sessions.get(token, self.clock())
        if session is None:
            raise DomainError("UNAUTHENTICATED", "no valid session")
        self.sessions.delete(token)
        with self.db.transaction() as tx:
            self._audit(tx, decision_id=None, actor=session.user_id, action="auth.logout", source=Source.USER_INPUT)

    def _context(self, token: str | None, *, approver: bool = False, decision_id: str | None = None,
                 action: str = "auth.refused") -> ExecutionContext:
        session = self.sessions.get(token, self.clock())
        if session is None:
            raise self._refuse("UNAUTHENTICATED", "a valid session is required", decision_id=decision_id,
                               actor="anonymous", action="auth.refused")
        if approver and session.role != Role.APPROVER:
            state = self._decision_state(decision_id) if decision_id else None
            raise self._refuse("FORBIDDEN", "only an approver may do this (NFR-06)", decision_id=decision_id,
                               actor=session.user_id, action=action, state=state)
        return ExecutionContext(session.user_id, session.role, self._now())

    # --- Loading ------------------------------------------------------------------------------------------------------

    def _decision(self, decision_id: str) -> tuple[DecisionRecord, int]:
        loaded = repo.load_decision(self.db.read(), decision_id)
        if loaded is None:
            raise DomainError("NOT_FOUND", f"no decision {decision_id}")
        return DecisionRecord.model_validate(loaded[0]), loaded[1]

    def _decision_state(self, decision_id: str) -> S | None:
        loaded = repo.load_decision(self.db.read(), decision_id)
        return None if loaded is None else S(loaded[0]["state"])

    def _scenario(self, scenario_id: str) -> _Scenario:
        row = repo.load_scenario_row(self.db.read(), scenario_id)
        if row is None:
            raise DomainError("NOT_FOUND", f"no scenario {scenario_id}")
        return loads_scenario(row["scenario_json"])

    def _intake_context(self, ctx: ExecutionContext, shipment_id: Any = None) -> _IntakeContext:
        return _IntakeContext(schemas=self.schemas, recognized_types=tuple(t for t in ScenarioType if t != ScenarioType.OTHER),
                              keyword_table=self.keyword_table, adapter_facts=self._adapter_facts(shipment_id, ctx),
                              coverage_findings=(), actor_id=ctx.actor_id, now=ctx.now, ids=self.ids, data_origin="user")

    def _adapter_facts(self, shipment_id: Any, ctx: ExecutionContext) -> tuple[_Fact, ...]:
        """FR-SEN-13: the affected shipment's dataset record as simulated adapter facts, re-supplied on every intake
        call. Its quantity and packaging satisfy a route plan's shipment inputs (D3); a user fact with another value
        is a conflict the clarification loop resolves. IDs are stable per shipment and input."""
        if not isinstance(shipment_id, str):
            return ()
        record = next((s for s in self.adapter.load([DataRequest(entity_type="shipment", ids=None)]).shipments
                       if s.shipment_id == shipment_id), None)
        if record is None:
            return ()
        values = (("shipment_quantity", record.quantity, "inventory_units"),
                  ("packaging_profile", record.packaging_profile.model_dump(mode="json"), None))
        return tuple(_Fact(fact_id=f"adapter:{shipment_id}:{name}", name=name, value=value, unit=unit,
                           basis=Basis.SIMULATED, evidence_ids=(), extraction_method=ExtractionMethod.ADAPTER,
                           confirmation=Confirmation.CONFIRMED, entered_by=ADAPTER, entered_at=ctx.now,
                           mapping_status="mapped") for name, value, unit in values)

    def _evidence(self, scenario_id: str) -> tuple[list[_EvidenceRecord], list[EvidenceRecord]]:
        """Effective evidence: stored records with their verification events applied (ADR-31)."""
        kernel, contract = [], []
        for record, verification in repo.load_evidence(self.db.read(), scenario_id):
            raw = _EvidenceRecord(**{**{k: getattr(record, k) for k in _EvidenceRecord.__dataclass_fields__ if k != "claims"},
                                     "claims": ()})
            events = [] if verification is None else [_VerificationEvent(record.evidence_id, *verification)]
            effective = _effective(raw, events)
            kernel.append(effective)
            contract.append(changed(record, verification_status=effective.verification_status,
                                    verified_by=effective.verified_by, verified_at=effective.verified_at))
        return kernel, contract

    def _baseline_inputs(self, scenario: _Scenario) -> EffectiveInputs:
        """The scenario's usable facts as run inputs, each based on its linked evidence (FR-EVD-06, FR-EVD-07)."""
        by_id = {f.fact_id: f for f in scenario.facts}
        names = sorted({f.name for f in scenario.active_facts()})
        # Usable facts that agree are no conflict (FR-SEN-13); prefer the user's over adapter data, as the interpreter does.
        usable = [to_fact(min(found, key=lambda f: f.extraction_method == ExtractionMethod.ADAPTER), by_id)
                  for name in names if (found := scenario.usable_facts(name))]
        known = {f.name for f in INPUT_SCHEMA}
        return self._with_evidence(effective_inputs(usable, [n for n in scenario.answered_unknown if n in known]),
                                   scenario.scenario_id)

    def _with_evidence(self, inputs: EffectiveInputs, scenario_id: str) -> EffectiveInputs:
        """Each fact's basis from its linked, current, effective evidence (FR-EVD-06; P-38, P-39), overrides included."""
        records, _ = self._evidence(scenario_id)
        superseded = _superseded_ids(records)
        facts = []
        for fact in inputs.facts:
            linked = [r for r in records if r.evidence_id in fact.evidence_ids]
            basis = _compute_basis(fact.basis, linked, superseded) if linked else fact.basis
            facts.append(fact if basis == fact.basis else changed(fact, basis=basis))
        return effective_inputs(facts, inputs.unknown_inputs)

    # --- One run (contracts §11.5) -------------------------------------------------------------------------------------

    def _run(self, scenario: _Scenario, variant: Variant, previous: Run | None, ctx: ExecutionContext,
             inputs: EffectiveInputs | None = None) -> Run | ContractError:
        """A new run of the variant, or the reason it was rejected (nothing is written)."""
        baseline = self._baseline_inputs(scenario)
        resolved = self._with_evidence(inputs or resolve_effective_inputs(
            baseline.facts, variant.input_overrides, baseline.unknown_inputs, input_schema=INPUT_SCHEMA, ids=self.ids,
            now=ctx.now), scenario.scenario_id)
        _, evidence = self._evidence(scenario.scenario_id)
        run_id = self.ids()
        try:
            result: PipelineResult = run_pipeline(
                resolved, scenario_type=scenario.scenario_type, scenario_subtype=scenario.scenario_subtype,  # type: ignore[arg-type]
                adapter=self.adapter, rule_pack=self.rule_pack, evidence=evidence, run_id=run_id,
                variant_id=variant.variant_id, now=ctx.now)
        except RUN_FAILURES as exc:
            return ContractError(code="FIELD_INVALID", field=None, message=str(exc))
        made = make_run(run_id=run_id, variant_id=variant.variant_id, previous=previous, inputs=resolved,
                        outputs=result.outputs, trace=result.trace, dossier=result.dossier,
                        dossier_valid=result.validation.valid, created_by=ctx.actor_id, created_at=ctx.now)
        return made

    def _advance_to_pending(self, tx: Any, record: DecisionRecord, run: Run) -> DecisionRecord:
        """DETECTED → … → PENDING_APPROVAL on the decision variant's first valid run, one audit entry per transition."""
        state = record.state
        for target in state_machine.PIPELINE[state_machine.PIPELINE.index(state) + 1:]:
            self._audit(tx, decision_id=record.decision_id, actor="orchestrator", action="state.transitioned",
                        source=Source.TRACE_WORKFLOW, previous=state, new=target, run=run)
            state = target
        return changed(record, state=state, current_run_id=Id(run.run_id), current_dossier_version=run.dossier_version,
                       recommended_candidate_id=run.outputs.recommended_candidate_id)

    # --- Intake (FR-SEN-01 to FR-SEN-16, FR-RTE-*) ----------------------------------------------------------------------

    def submit_scenario(self, token: str | None, raw: Any) -> DecisionRecord:
        ctx = self._context(token)
        scenario_id = raw.get("scenario_id") if isinstance(raw, Mapping) else None
        digest = input_hash(raw)
        if isinstance(scenario_id, str):
            row = repo.load_scenario_row(self.db.read(), scenario_id)
            if row is not None:
                if row["input_hash"] == digest:
                    return self._decision(scenario_id)[0]  # idempotent replay (FR-SEN-14)
                raise self._refuse("IDEMPOTENCY_CONFLICT", "this scenario_id was submitted with different content",
                                   decision_id=None, actor=ctx.actor_id, action="scenario.input_rejected")
        given = raw.get("structured_facts") if isinstance(raw, Mapping) else None
        shipment_id = (given.get("affected_shipment_id") or {}).get("value") if isinstance(given, Mapping) else None
        result: _InterpretResult = _interpret(raw, self._intake_context(ctx, shipment_id))
        if result.errors or result.scenario is None:
            raise self._refuse(result.errors[0].code if result.errors else "FIELD_INVALID",
                               "; ".join(e.message for e in result.errors)[:300], decision_id=None, actor=ctx.actor_id,
                               action="scenario.input_rejected", field=result.errors[0].field if result.errors else None)
        scenario = result.scenario
        shipment = next((f.value for f in scenario.usable_facts("affected_shipment_id")), None)
        if isinstance(shipment, str) and (open_id := repo.open_decision_for_shipment(self.db.read(), shipment)):
            raise self._refuse("OPEN_DECISION_EXISTS", f"decision {open_id} is open for shipment {shipment} (FR-SEN-15)",
                               decision_id=None, actor=ctx.actor_id, action="scenario.input_rejected")
        with self.locks.hold(scenario.scenario_id):
            return self._route_and_store(ctx, scenario, digest, raw_shipment=shipment, new=True)

    def extract_intake(self, token: str | None, description: str, *, enabled: bool, timeout: int) -> dict[str, Any]:
        """Optional planner-only extraction; returned values remain proposals until normal intake submission."""
        ctx = self._context(token)
        if ctx.actor_role != Role.PLANNER:
            raise self._refuse("FORBIDDEN", "only a planner may extract scenario facts", decision_id=None,
                               actor=ctx.actor_id, action="intake.extraction_refused")
        try:
            return extract_intake(description, self.schemas, enabled=enabled, timeout=timeout)
        except IntakeInvalidOutput as exc:
            raise DomainError("LLM_INVALID_OUTPUT", str(exc)) from exc
        except IntakeInputError as exc:
            raise DomainError("FIELD_INVALID", str(exc), "description") from exc
        except IntakeProviderError as exc:
            raise DomainError("LLM_PROVIDER_ERROR", str(exc)) from exc
        except IntakeProviderUnavailable as exc:
            raise DomainError("LLM_UNAVAILABLE", str(exc)) from exc

    def _route_and_store(self, ctx: ExecutionContext, scenario: _Scenario, digest: str | None, *, raw_shipment: Any,
                         new: bool, previous_record: tuple[DecisionRecord, int] | None = None) -> DecisionRecord:
        decision = _route(scenario, self.registry, self.ids)
        if decision.analyzer_choice_question is not None:
            scenario = replace(scenario, clarification_questions=(*scenario.clarification_questions,
                                                                             decision.analyzer_choice_question))
        record = DecisionRecord(decision_id=scenario.scenario_id, state=S.RECEIVED, analyzer=None, workspace_id=None,
                                decision_variant_id=None, current_run_id=None, current_dossier_version=None,
                                recommended_candidate_id=None, source=Source.TRACE_WORKFLOW, approval=None,
                                rejection=None, execution=None, withdrawal=None)
        if previous_record is not None:
            record = changed(previous_record[0], state=S.RECEIVED)
        workspace = baseline = run = None
        failure: ContractError | None = None
        if decision.outcome == "routed":
            assert decision.selected_analyzer is not None
            workspace, baseline = create_workspace(scenario.scenario_id, self.ids, ctx.actor_id)
            record = changed(record, state=S.DETECTED, analyzer=AnalyzerRef(analyzer_id=decision.selected_analyzer[0],
                                                                             analyzer_version=decision.selected_analyzer[1]),
                             workspace_id=workspace.workspace_id, decision_variant_id=baseline.variant_id)
            outcome = self._run(scenario, baseline, None, ctx)
            run, failure = (outcome, None) if isinstance(outcome, Run) else (None, outcome)
        else:
            record = changed(record, state=decision.target_state)
        with self.db.transaction() as tx:
            if new:
                repo.insert_scenario(tx, scenario.scenario_id, digest or "", dumps_scenario(scenario), ctx.actor_id, ctx.now)
            else:
                repo.update_scenario(tx, scenario.scenario_id, dumps_scenario(scenario))
            by_id = {f.fact_id: f for f in scenario.facts}
            repo.insert_facts(tx, scenario.scenario_id, [to_fact(f, by_id) for f in scenario.active_facts()])
            self._audit(tx, decision_id=scenario.scenario_id, actor=ctx.actor_id,
                        action="scenario.submitted" if new else "clarification.answered", source=Source.USER_INPUT,
                        new=S.RECEIVED if new else None, inputs=f"{len(scenario.facts)} facts")
            if previous_record is not None:
                self._audit(tx, decision_id=scenario.scenario_id, actor="orchestrator", action="state.transitioned",
                            source=Source.TRACE_WORKFLOW, previous=previous_record[0].state, new=S.RECEIVED)
            self._audit(tx, decision_id=scenario.scenario_id, actor="router", action="routing.decided",
                        source=Source.USER_INPUT, outputs=decision.reason)
            if record.state != S.RECEIVED:
                self._audit(tx, decision_id=scenario.scenario_id, actor="orchestrator", action="state.transitioned",
                            source=Source.TRACE_WORKFLOW, previous=S.RECEIVED,
                            new=S.DETECTED if workspace else record.state)
            if workspace is not None and baseline is not None:
                repo.insert_workspace(tx, workspace.workspace_id, scenario.scenario_id, baseline.variant_id, ctx.now)
                repo.insert_variant(tx, workspace.workspace_id, baseline)
                self._audit(tx, decision_id=scenario.scenario_id, actor="orchestrator", action="workspace.created",
                            source=Source.TRACE_WORKFLOW, new=S.DETECTED, variant_id=baseline.variant_id)
                if run is not None:
                    repo.insert_run(tx, run)
                    self._audit(tx, decision_id=scenario.scenario_id, actor="orchestrator", action="run.created",
                                source=run.source, run=run)
                    record = self._advance_to_pending(tx, record, run)
                else:
                    self._audit(tx, decision_id=scenario.scenario_id, actor="orchestrator", action="run.rejected",
                                source=Source.USER_INPUT, variant_id=baseline.variant_id,
                                outputs=failure.message if failure else "")
            if previous_record is None:
                repo.insert_decision(tx, record.model_dump(mode="json"), raw_shipment if isinstance(raw_shipment, str)
                                     else None, ctx.now)
            else:
                repo.update_decision_guarded(tx, record.model_dump(mode="json"),
                                             expected_state=previous_record[0].state.value,
                                             expected_row_version=previous_record[1], now=ctx.now)
        return record

    def submit_clarifications(self, token: str | None, decision_id: str, *, answers: Sequence[Mapping[str, Any]] = (),
                              confirmations: Sequence[tuple[str, bool]] = (),
                              type_confirmation: Mapping[str, Any] | None = None) -> DecisionRecord:
        ctx = self._context(token)
        with self.locks.hold(decision_id):
            record, version = self._decision(decision_id)
            if record.state not in (S.NEEDS_CLARIFICATION, S.COVERAGE_UNAVAILABLE):
                raise self._refuse(state_machine.INVALID_TRANSITION, f"clarifications are not accepted in {record.state}",
                                   decision_id=decision_id, actor=ctx.actor_id, action="state.transition_refused",
                                   state=record.state)
            scenario = self._scenario(decision_id)
            confirmed = None if type_confirmation is None else _TypeConfirmation(type_confirmation["scenario_type"],
                                                                                   type_confirmation.get("subtype"))
            shipment_id = next((f.value for f in scenario.usable_facts("affected_shipment_id")), None)
            result = _apply_answers(scenario, [_Answer(**a) for a in answers], list(confirmations), confirmed,
                                    self._intake_context(ctx, shipment_id))
            if result.errors or result.scenario is None:
                raise self._refuse(result.errors[0].code, "; ".join(e.message for e in result.errors)[:300],
                                   decision_id=decision_id, actor=ctx.actor_id, action="clarification.answered",
                                   state=record.state, field=result.errors[0].field)
            shipment = next((f.value for f in result.scenario.usable_facts("affected_shipment_id")), None)
            return self._route_and_store(ctx, result.scenario, None, raw_shipment=shipment, new=False,
                                         previous_record=(record, version))

    def withdraw(self, token: str | None, decision_id: str, reason: str) -> DecisionRecord:
        ctx = self._context(token)
        with self.locks.hold(decision_id):
            record, version = self._decision(decision_id)
            if not reason.strip():
                raise self._refuse("FIELD_INVALID", "a withdrawal needs a reason", decision_id=decision_id,
                                   actor=ctx.actor_id, action="scenario.withdrawn", state=record.state, field="reason")
            if not state_machine.allowed(record.state, S.WITHDRAWN):
                raise self._refuse(state_machine.INVALID_TRANSITION, f"{record.state} cannot be withdrawn",
                                   decision_id=decision_id, actor=ctx.actor_id, action="state.transition_refused",
                                   state=record.state)
            with self.db.transaction() as tx:
                audit_id = self._audit(tx, decision_id=decision_id, actor=ctx.actor_id, action="scenario.withdrawn",
                                       source=Source.USER_INPUT, previous=record.state, new=S.WITHDRAWN,
                                       inputs=f"reason: {reason}")
                updated = changed(record, state=S.WITHDRAWN, withdrawal=AuditPointer(audit_id=audit_id))
                repo.insert_outcome(tx, "withdrawals", decision_id, {"audit_id": audit_id, "reason": reason,
                                                                      "by": ctx.actor_id, "at": ctx.now})
                repo.update_decision_guarded(tx, updated.model_dump(mode="json"), expected_state=record.state.value,
                                             expected_row_version=version, now=ctx.now)
            return updated

    # --- Evidence (FR-EVD-01 to FR-EVD-07) ---------------------------------------------------------------------------

    def add_evidence(self, token: str | None, decision_id: str, raw: Any) -> EvidenceRecord:
        ctx = self._context(token)
        with self.locks.hold(decision_id):
            self._decision(decision_id)  # NOT_FOUND before anything is validated or written
            existing = [r.evidence_id for r, _ in repo.load_evidence(self.db.read(), decision_id)]
            made = _validate_new(raw, origin="user", evidence_id=self.ids(), actor_id=ctx.actor_id, now=ctx.now,
                                 existing_ids=existing)
            if isinstance(made, list):
                raise self._refuse(made[0].code, "; ".join(e.message for e in made)[:300], decision_id=decision_id,
                                   actor=ctx.actor_id, action="evidence.rejected", field=made[0].field)
            record = to_evidence_record(made)
            with self.db.transaction() as tx:
                repo.insert_evidence(tx, decision_id, record)
                self._audit(tx, decision_id=decision_id, actor=ctx.actor_id, action="evidence.added",
                            source=record.source, inputs=record.evidence_id)
            return record

    def verify_evidence(self, token: str | None, decision_id: str, evidence_id: str) -> DecisionRecord:
        """Mark a record human_verified (an append-only event, ADR-31) and re-run the decision variant (FR-EVD-07)."""
        ctx = self._context(token)
        with self.locks.hold(decision_id):
            self._decision(decision_id)
            stored = {r.evidence_id: (r, v) for r, v in repo.load_evidence(self.db.read(), decision_id)}
            if evidence_id not in stored:
                raise self._refuse("UNKNOWN_EVIDENCE", f"no evidence {evidence_id}", decision_id=decision_id,
                                   actor=ctx.actor_id, action="evidence.rejected")
            kernel, _ = self._evidence(decision_id)
            target = next(r for r in kernel if r.evidence_id == evidence_id)
            event = _validate_verification(target, actor_id=ctx.actor_id, now=ctx.now)
            if isinstance(event, ContractError):
                raise self._refuse(event.code, event.message, decision_id=decision_id, actor=ctx.actor_id,
                                   action="evidence.rejected", field=event.field)
            if stored[evidence_id][1] is not None:
                return self._decision(decision_id)[0]  # already verified: the earliest event counts
            with self.db.transaction() as tx:
                repo.insert_verification(tx, self.ids(), evidence_id, ctx.actor_id, ctx.now)
                self._audit(tx, decision_id=decision_id, actor=ctx.actor_id, action="evidence.verified",
                            source=Source.USER_INPUT, inputs=evidence_id)
            record, version = self._decision(decision_id)
            if record.decision_variant_id is None or record.state not in (S.PENDING_APPROVAL, *state_machine.PIPELINE):
                return record
            variant = self._variant(record, record.decision_variant_id)
            self._commit_run(ctx, record, version, variant, None, action="run.created")
            return self._decision(decision_id)[0]

    # --- Workspace (FR-WS-01 to FR-WS-15) ------------------------------------------------------------------------------

    def _variant(self, record: DecisionRecord, variant_id: str) -> Variant:
        assert record.workspace_id is not None
        variant = next((v for v in repo.load_variants(self.db.read(), record.workspace_id) if v.variant_id == variant_id), None)
        if variant is None:
            raise DomainError("NOT_FOUND", f"no variant {variant_id} in this workspace")
        return variant

    def get_workspace(self, token: str | None, decision_id: str) -> tuple[Workspace, list[Variant], list[EvaluatedControl]]:
        self._context(token)
        record, _ = self._decision(decision_id)
        if record.workspace_id is None or record.decision_variant_id is None:
            raise DomainError("NOT_FOUND", "this decision has no workspace yet")
        variants = repo.load_variants(self.db.read(), record.workspace_id)
        workspace = Workspace(workspace_id=record.workspace_id, scenario_id=record.decision_id,
                              baseline_variant_id=variants[0].variant_id, variant_ids=[v.variant_id for v in variants],
                              decision_variant_id=record.decision_variant_id)
        controls = control_catalog(self._baseline_inputs(self._scenario(decision_id)), self.adapter.load(ALL_DATA))
        return workspace, variants, controls

    def _commit_run(self, ctx: ExecutionContext, record: DecisionRecord, version: int, variant: Variant,
                    inputs: EffectiveInputs | None, *, action: str, updated_variant: Variant | None = None,
                    new_variant: bool = False) -> Any:
        """Run the variant and, if the run is valid, commit it with its variant and decision pointers (§11.5 step 9)."""
        scenario = self._scenario(record.decision_id)
        previous = repo.latest_run(self.db.read(), variant.variant_id)
        run = self._run(scenario, updated_variant or variant, previous, ctx, inputs)
        if isinstance(run, ContractError):
            raise self._refuse(run.code, run.message, decision_id=record.decision_id, actor=ctx.actor_id,
                               action="run.rejected" if action == "run.created" else "variant.edit_rejected",
                               state=record.state)
        decision_run = variant.variant_id == record.decision_variant_id
        with self.db.transaction() as tx:
            if new_variant:
                repo.insert_variant(tx, record.workspace_id, updated_variant or variant)  # type: ignore[arg-type]
            elif updated_variant is not None:
                repo.update_variant(tx, updated_variant)
            repo.insert_run(tx, run)
            self._audit(tx, decision_id=record.decision_id, actor=ctx.actor_id, action=action,
                        source=Source.USER_INPUT if action != "run.created" else run.source, run=run)
            if decision_run and record.state in state_machine.PIPELINE[:-1]:
                updated = self._advance_to_pending(tx, record, run)
            elif decision_run and record.state == S.PENDING_APPROVAL:
                updated = changed(record, current_run_id=Id(run.run_id), current_dossier_version=run.dossier_version,
                                  recommended_candidate_id=run.outputs.recommended_candidate_id)
                self._audit(tx, decision_id=record.decision_id, actor="orchestrator", action="dossier.versioned",
                            source=Source.TRACE_WORKFLOW, previous=S.PENDING_APPROVAL, new=S.PENDING_APPROVAL, run=run)
            else:
                updated = record
            if updated != record:
                repo.update_decision_guarded(tx, updated.model_dump(mode="json"), expected_state=record.state.value,
                                             expected_row_version=version, now=ctx.now)
        return run

    def _editable(self, ctx: ExecutionContext, decision_id: str) -> tuple[DecisionRecord, int]:
        record, version = self._decision(decision_id)
        if record.workspace_id is None or record.state in (S.REJECTED, S.WITHDRAWN, S.EXECUTED_SIMULATED):
            raise self._refuse(state_machine.INVALID_TRANSITION, f"the workspace cannot change in {record.state}",
                               decision_id=decision_id, actor=ctx.actor_id, action="variant.edit_rejected",
                               state=record.state)
        return record, version

    def create_variant(self, token: str | None, decision_id: str, source_variant_id: str, name: str) -> Run:
        ctx = self._context(token)
        with self.locks.hold(decision_id):
            record, version = self._editable(ctx, decision_id)
            workspace, variants, _ = self.get_workspace(token, decision_id)
            source = next((v for v in variants if v.variant_id == source_variant_id), None)
            if source is None:
                raise self._refuse("FIELD_INVALID", "unknown source variant", decision_id=decision_id, actor=ctx.actor_id,
                                   action="variant.edit_rejected", state=record.state, field="source_variant_id")
            made = create_variant(workspace, source, name, self.ids, ctx.actor_id)
            if isinstance(made, ContractError):
                raise self._refuse(made.code, made.message, decision_id=decision_id, actor=ctx.actor_id,
                                   action="variant.edit_rejected", state=record.state, field=made.field)
            _, variant = made
            return self._commit_run(ctx, record, version, variant, None, action="variant.created",  # type: ignore[no-any-return]
                                    updated_variant=variant, new_variant=True)

    def edit_variant(self, token: str | None, decision_id: str, variant_id: str, edits: Sequence[InputEdit]) -> Run:
        ctx = self._context(token)
        with self.locks.hold(decision_id, variant_id):
            record, version = self._editable(ctx, decision_id)
            variant = self._variant(record, variant_id)
            scenario = self._scenario(decision_id)
            baseline = self._baseline_inputs(scenario)
            result = validate_edits(
                variant, edits, controls=control_catalog(baseline, self.adapter.load(ALL_DATA)),
                data=self.adapter.load(ALL_DATA), input_schema=INPUT_SCHEMA,
                decision_variant_id=record.decision_variant_id or "",
                decision_state=record.state, baseline=baseline, ids=self.ids, actor=ctx.actor_id, now=ctx.now)
            if isinstance(result, list):
                raise self._refuse(result[0].code, "; ".join(e.message for e in result)[:300], decision_id=decision_id,
                                   actor=ctx.actor_id, action="variant.edit_rejected", state=record.state,
                                   field=result[0].field)
            updated, inputs = result
            return self._commit_run(ctx, record, version, variant, inputs, action="variant.edited",  # type: ignore[no-any-return]
                                    updated_variant=updated)

    def reset_variant(self, token: str | None, decision_id: str, variant_id: str) -> Run:
        ctx = self._context(token)
        with self.locks.hold(decision_id, variant_id):
            record, version = self._editable(ctx, decision_id)
            reset = reset_variant(self._variant(record, variant_id), record.decision_variant_id or "", record.state)
            if isinstance(reset, ContractError):
                raise self._refuse(reset.code, reset.message, decision_id=decision_id, actor=ctx.actor_id,
                                   action="variant.edit_rejected", state=record.state, field=reset.field)
            return self._commit_run(ctx, record, version, reset, None, action="variant.reset",  # type: ignore[no-any-return]
                                    updated_variant=reset)

    def set_decision_variant(self, token: str | None, decision_id: str, variant_id: str) -> DecisionRecord:
        """FR-WS-10: any role, audited (ADR-32). In PENDING_APPROVAL the decision takes that variant's latest run."""
        ctx = self._context(token)
        with self.locks.hold(decision_id, variant_id):
            record, version = self._editable(ctx, decision_id)
            if record.state in (S.APPROVED,):
                raise self._refuse("VARIANT_LOCKED", "the decision is approved", decision_id=decision_id,
                                   actor=ctx.actor_id, action="decision_variant.changed", state=record.state)
            self._variant(record, variant_id)
            run = repo.latest_run(self.db.read(), variant_id)
            pending = record.state == S.PENDING_APPROVAL
            updated = changed(record, decision_variant_id=Id(variant_id),
                              current_run_id=Id(run.run_id) if pending and run else record.current_run_id,
                              current_dossier_version=run.dossier_version if pending and run else record.current_dossier_version,
                              recommended_candidate_id=run.outputs.recommended_candidate_id if pending and run
                              else record.recommended_candidate_id)
            with self.db.transaction() as tx:
                self._audit(tx, decision_id=decision_id, actor=ctx.actor_id, action="decision_variant.changed",
                            source=Source.USER_INPUT, previous=record.state, new=record.state, variant_id=variant_id,
                            dossier_version=updated.current_dossier_version)
                repo.update_decision_guarded(tx, updated.model_dump(mode="json"), expected_state=record.state.value,
                                             expected_row_version=version, now=ctx.now)
            return updated

    def compare_variants(self, token: str | None, decision_id: str, variant_ids: Sequence[str]) -> ComparisonView:
        self._context(token)
        record, _ = self._decision(decision_id)  # an unknown workspace is 404
        own = {v.variant_id for v in repo.load_variants(self.db.read(), record.workspace_id)} if record.workspace_id else set()
        if not set(variant_ids) <= own:
            raise DomainError("FIELD_INVALID", "compare variants of this workspace only", "variant_ids")
        runs = [repo.latest_run(self.db.read(), v) for v in variant_ids]
        view = compare([r for r in runs if r is not None])
        if isinstance(view, ContractError) or None in runs:
            raise DomainError("FIELD_INVALID", "compare 2 to 4 variants of this decision that have runs", "variant_ids")
        return view

    # --- Approval, rejection, execution (FR-ORC-03 to FR-ORC-09) ---------------------------------------------------------

    def approve(self, token: str | None, decision_id: str, *, candidate_id: str, dossier_version: str,
                comment: str | None = None, acknowledgements: Sequence[str] = ()) -> DecisionRecord:
        ctx = self._context(token, approver=True, decision_id=decision_id, action="approval.refused")  # guards 1, 2
        with self.locks.hold(decision_id):
            record, version = self._decision(decision_id)

            def refuse(code: str, message: str) -> DomainError:
                return self._refuse(code, message, decision_id=decision_id, actor=ctx.actor_id,
                                    action="approval.refused", state=record.state)

            if record.state != S.PENDING_APPROVAL:  # guard 3
                raise refuse(state_machine.INVALID_TRANSITION, f"approval needs PENDING_APPROVAL, not {record.state}")
            run = repo.load_run(self.db.read(), record.current_run_id or "")
            assert run is not None
            if candidate_id not in run.outputs.analyzer_output.recovery.candidates:  # guard 4
                raise refuse("CANDIDATE_NOT_IN_DOSSIER", f"{candidate_id} is not a candidate of the current dossier")
            if dossier_version != record.current_dossier_version:  # guard 5 (EC-DOS-03)
                raise refuse("STALE_DOSSIER_VERSION", "the dossier changed; review the current version")
            fresh = self._fresh_compliance(record, run, ctx)  # guard 6: server-side, current rule config
            if fresh is not True and candidate_id not in fresh:
                raise refuse("CANDIDATE_NOT_COMPLIANT", f"{candidate_id} does not pass every rule (FR-ORC-04)")
            required = run.dossier.sections[8].content.get("required_acknowledgements") or []
            missing = [a for a in required if a not in acknowledgements]  # type: ignore[union-attr]
            if missing:  # guard 7
                raise refuse("ACKNOWLEDGEMENT_REQUIRED", f"acknowledge: {missing}")
            with self.db.transaction() as tx:  # guard 8: the guarded update
                audit_id = self._audit(tx, decision_id=decision_id, actor=ctx.actor_id, action="approval.granted",
                                       source=Source.USER_INPUT, previous=S.PENDING_APPROVAL, new=S.APPROVED, run=run,
                                       inputs=f"candidate {candidate_id}; comment: {comment or ''}")
                updated = changed(record, state=S.APPROVED, approval=Approval(candidate_id=candidate_id,
                                                                               dossier_version=dossier_version,
                                                                               audit_id=audit_id))
                repo.insert_outcome(tx, "approvals", decision_id, {
                    "candidate_id": candidate_id, "dossier_version": dossier_version, "approver_id": ctx.actor_id,
                    "comment": comment, "acknowledgements": list(acknowledgements), "approved_at": ctx.now})
                repo.update_decision_guarded(tx, updated.model_dump(mode="json"), expected_state=S.PENDING_APPROVAL.value,
                                             expected_row_version=version, now=ctx.now)
            return updated

    def _fresh_compliance(self, record: DecisionRecord, run: Run, ctx: ExecutionContext) -> set[str] | bool:
        """Guard 6: re-run the current inputs with the current rule configuration; the compliant candidates."""
        scenario = self._scenario(record.decision_id)
        _, evidence = self._evidence(record.decision_id)
        try:
            again = run_pipeline(run.effective_input_snapshot, scenario_type=scenario.scenario_type,  # type: ignore[arg-type]
                                 scenario_subtype=scenario.scenario_subtype, adapter=self.adapter,
                                 rule_pack=self.rule_pack, evidence=evidence, run_id=run.run_id,
                                 variant_id=run.variant_id, now=ctx.now)
        except (*RUN_FAILURES, RulePackUnavailable):
            return set()  # fail closed: nothing is compliant
        return {cid for cid, result in again.outputs.compliance_results.items() if result.compliant}

    def reject(self, token: str | None, decision_id: str, reason: str) -> DecisionRecord:
        ctx = self._context(token, approver=True, decision_id=decision_id, action="approval.refused")
        with self.locks.hold(decision_id):
            record, version = self._decision(decision_id)
            if not reason.strip():
                raise self._refuse("FIELD_INVALID", "a rejection needs a reason", decision_id=decision_id,
                                   actor=ctx.actor_id, action="approval.refused", state=record.state, field="reason")
            if record.state != S.PENDING_APPROVAL:
                raise self._refuse(state_machine.INVALID_TRANSITION, f"rejection needs PENDING_APPROVAL, not {record.state}",
                                   decision_id=decision_id, actor=ctx.actor_id, action="state.transition_refused",
                                   state=record.state)
            with self.db.transaction() as tx:
                audit_id = self._audit(tx, decision_id=decision_id, actor=ctx.actor_id, action="rejection.recorded",
                                       source=Source.USER_INPUT, previous=record.state, new=S.REJECTED,
                                       inputs=f"reason: {reason}")
                updated = changed(record, state=S.REJECTED, rejection=AuditPointer(audit_id=audit_id))
                repo.insert_outcome(tx, "rejections", decision_id, {"audit_id": audit_id, "reason": reason,
                                                                     "by": ctx.actor_id, "at": ctx.now})
                repo.update_decision_guarded(tx, updated.model_dump(mode="json"), expected_state=record.state.value,
                                             expected_row_version=version, now=ctx.now)
            return updated

    def execute(self, token: str | None, decision_id: str) -> DecisionRecord:
        """FR-ORC-07: simulated execution; no outbound call is made."""
        ctx = self._context(token, approver=True, decision_id=decision_id, action="approval.refused")
        with self.locks.hold(decision_id):
            record, version = self._decision(decision_id)
            if record.state != S.APPROVED:
                raise self._refuse(state_machine.INVALID_TRANSITION, f"execution needs APPROVED, not {record.state}",
                                   decision_id=decision_id, actor=ctx.actor_id, action="state.transition_refused",
                                   state=record.state)
            execution = Execution(source="simulated", executed_by=Id(ctx.actor_id), executed_at=ctx.now)
            with self.db.transaction() as tx:
                self._audit(tx, decision_id=decision_id, actor=ctx.actor_id, action="execution.simulated",
                            source=Source.SIMULATED, previous=S.APPROVED, new=S.EXECUTED_SIMULATED,
                            dossier_version=record.current_dossier_version)
                updated = changed(record, state=S.EXECUTED_SIMULATED, execution=execution)
                repo.insert_outcome(tx, "executions", decision_id, execution.model_dump(mode="json"))
                repo.update_decision_guarded(tx, updated.model_dump(mode="json"), expected_state=S.APPROVED.value,
                                             expected_row_version=version, now=ctx.now)
            return updated

    # --- Reads ----------------------------------------------------------------------------------------------------------

    def get_scenario(self, token: str | None, scenario_id: str) -> tuple[DecisionRecord, _Scenario]:
        self._context(token)
        return self._decision(scenario_id)[0], self._scenario(scenario_id)

    def facts_of(self, scenario: _Scenario) -> list[Any]:
        """The scenario's stored facts as contract `Fact`s (active ones), for views."""
        by_id = {f.fact_id: f for f in scenario.facts}
        return [to_fact(f, by_id) for f in scenario.active_facts()]

    def verify_evidence_by_id(self, token: str | None, evidence_id: str) -> EvidenceRecord:
        """`POST /evidence/{id}/verify`: verify, re-run the decision variant if needed, return the effective record."""
        self._context(token)
        scenario_id = repo.evidence_scenario(self.db.read(), evidence_id)
        if scenario_id is None:
            raise DomainError("NOT_FOUND", f"no evidence {evidence_id}")
        self.verify_evidence(token, scenario_id, evidence_id)
        return next(r for r in self._evidence(scenario_id)[1] if r.evidence_id == evidence_id)

    def list_analyzers(self, token: str | None) -> list[dict[str, Any]]:
        self._context(token)
        catalog = [c.model_dump(mode="json") for c in CATALOG]
        return [{"analyzer_id": ref.analyzer_id, "version": ref.version,
                 "scenario_types": [t.value for t in ref.scenario_types], "subtypes": [t.value for t in ref.subtypes],
                 "input_schema": [f.model_dump(mode="json") for f in ref.input_schema],
                 "control_catalog_definition": catalog} for ref in self.schemas]

    def network_dataset(self, token: str | None) -> dict[str, Any]:
        """The simulated network, every record labelled simulated, with the dataset version."""
        self._context(token)
        data = self.adapter.load(ALL_DATA)
        return {"dataset_version": data.dataset_version, "source": Source.SIMULATED.value,
                **{name: [r.model_dump(mode="json") for r in getattr(data, name)]
                   for name in ("nodes", "node_authorizations", "segments", "route_profiles", "tcus", "carriers",
                                "climate_profiles", "shipments")}}

    def health(self, *, llm_enabled: bool) -> dict[str, Any]:
        """FR-API-19: no secrets, no user list."""
        return {"status": "ok", "data_adapter": self.adapter.name,
                "analyzers": [ref.analyzer_id for ref in self.schemas],
                "dataset_version": self.adapter.dataset_version(),
                "versions": run_versions(self.rule_pack, self.adapter.dataset_version()).model_dump(mode="json"),
                "sap_genai_hub_enabled": llm_enabled, "auth_configured": bool(self.users),
                "auth_mode": "demo"}


    def get_decision(self, token: str | None, decision_id: str) -> DecisionRecord:
        self._context(token)
        return self._decision(decision_id)[0]

    def get_dossier(self, token: str | None, decision_id: str) -> Dossier:
        """The decision's current dossier, with section 10 rendered from its audit log when read (D6)."""
        self._context(token)
        record, _ = self._decision(decision_id)
        run = repo.load_run(self.db.read(), record.current_run_id or "")
        if run is None:
            raise DomainError("DOSSIER_NOT_AVAILABLE", f"no valid dossier yet in {record.state}")
        return with_audit_history(run.dossier, repo.load_audit(self.db.read(), decision_id), decision_id=decision_id)

    def get_run(self, token: str | None, run_id: str) -> Run:
        self._context(token)
        run = repo.load_run(self.db.read(), run_id)
        if run is None:
            raise DomainError("NOT_FOUND", f"no run {run_id}")
        return run

    def get_audit(self, token: str | None, decision_id: str) -> list[AuditEntry]:
        self._context(token)
        self._decision(decision_id)  # ADR-16: an unknown decision is 404
        return repo.load_audit(self.db.read(), decision_id)

    def has_scenario(self, scenario_id: str) -> bool:
        return repo.load_scenario_row(self.db.read(), scenario_id) is not None

