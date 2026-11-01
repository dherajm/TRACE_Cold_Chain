# Continuation prompt: TRACE, after the M7 closeout (written 2026-10-31, updated 2026-11-01)

Paste everything below the line into a new session that has this repository checked out on branch
`claude/trace-m7-traces-dossier`.

---

You are continuing work on **TRACE**, an SAP Hackfest supply-chain disruption simulator with a deterministic Python core. The repository's documents are authoritative. Read them before you change anything:

- `CLAUDE.md`: engineering rules, conventions, ranking rules, golden values, and build order.
- `docs/PRODUCT SPEC.md`: requirements, edge cases (§14), and acceptance criteria (§15).
- `docs/AGENT CONTRACTS.md`: component contracts and the pending-decision register (§13, §14).
- `docs/TECHNICAL DESIGN.md`: module design, the milestone table (§16), and the M8 batch plan.
- `docs/ARCHITECTURE.md`: ADRs and the module dependency map (§16.2).

## Working agreement (the owner's standing rules)

- Do not commit, push, merge, or touch `main` without the owner's explicit approval in this session. Never reset, clean, rebase, or switch branches. Preserve all existing work.
- No secrets in the repo. Never fabricate data, sources, evidence, or provenance. Never use validation bypasses (`model_construct`, optional `source`, placeholder sources).
- Never resolve an owner decision silently. If the spec does not define something you need, name the exact gap and ask for that one decision.
- Do not reopen approved decisions: P-05, P-06, P-07, P-40, P-51, C-01, C-08, C-09, C-10 (except D-E2), C-11, T-1, TID-1, the claim-ID scheme, SEN-DER-01, P-27, and the M7 closeout decisions D1 to D6 (2026-11-01). Keep P-50 deferred.
- Report exactly what changed, which tests were added, the exact commands run, and the results. Never mark a milestone complete unless all of its tests pass. **M7 is complete except its M9-dependent rows** (EC-DOS-03, the PENDING_APPROVAL part of AC-23, AC-04).
- After code changes, run `graphify update .` (AST only). Run the full suite under `-W error` before any commit that touches backend logic.

## Environment

- Python 3.11 with Pydantic v2. From the repository root:
  - `python3.11 -m venv .venv`
  - `.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt`
- Tests, from `backend/`: `../.venv/bin/pytest -W error -q -p no:cacheprovider`. Expected at handoff: **2,891 passed**.
- Focused suites: `tests/unit/dossier`, `tests/unit/traces`, `tests/unit/compliance`, `tests/unit/interpreter`, `tests/analyzers`, `tests/regression`, `tests/architecture`, `tests/contract`.
- `graphify-out/` is not committed (it is a local cache). Rebuild it with `graphify update .` if graphify is installed; the CLAUDE.md graphify rules apply once it exists.

## Where things stand

Everything below is committed on this branch.

**Built and tested (M7 core, transport candidates only):**

- **Run trace.** `traces/builder.py`, `traces/registry.py`, `traces/positions.py`, and `traces/closure.py`.
- **Output layout and catalogue.** `models/output_layout.py`.
- **Contract-facing engine outputs and their traces:**
  - Stock-out Clock: `engines/stockout/boundary.py`, `engines/stockout/trace.py`;
  - TTCE: `engines/ttce/boundary.py`, `engines/ttce/trace.py`;
  - Recovery Planner: `recovery/boundary.py`, `recovery/trace.py`, `recovery/selection.py`;
  - Compliance Engine: `compliance/boundary.py`, `compliance/trace.py`.
- **Dossier.**
  - `models/dossier_document.py`: `Dossier`, `DossierSection`, `DossierRequest` in its "component outputs" M7 form, and the claim helpers.
  - `dossier/builder.py`: all ten sections; section 10 says "Not available" until M9.
  - `dossier/canonical.py`: `hash_view` and `compute_dossier_version` (scope ADR-09B).
  - `dossier/validator.py`: `validate_dossier`, covering every code in contracts §10.5 and §10.6.
  - `analyzers/transport_disruption/dossier.py`: section 3 and 4 claims, and `fact_claim_kinds()` from the schema field types.
- **Derived facts (batch 7C).** `interpreter/rules.py` and `interpreter/trace.py`.
  - Rule `SEN-DER-01`, owned by `scenario-interpreter`, at version `interpreter_derivation_version = "sen-derivation-v1"`.
  - Entries sit at `/derived_inputs/<input name>`.
  - A derived fact is read through its trace entry, never by its fact ID.
  - The interpreter never derives from a derived fact. Chains are supported and tested at the trace layer only.
- **M8 batch 8A (preserve it; do not extend it yet).**
  - `models/run_outputs.py` (`AnalyzerRunOutput`, `RunOutputs`).
  - `analyzers/transport_disruption/run.py` (`run_transport` over `TransportRunInputs`, with the trace builder injected by the caller).
  - The test `Pipeline` (`tests/unit/compliance/contract_builders.py`) runs through it and plays the orchestrator's role.
- **Units (P-06, owner-approved).** The vocabulary is `inventory_units`, `hours`, `day`, `kg`, `celsius`, `minor_units`, `basis_points`. Use `day`, never `days`.
  - The code also uses `inventory_units_per_day` (`daily_demand`). The owner is **considering** approving it as an extra permitted unit, with `day` staying canonical.
  - **Do not record it as approved** until the owner confirms. If they do, add one clause to the P-06 register rows in Agent Contracts and the TD. No code change is needed.

**M7 closeout (owner decisions D1 to D6, approved 2026-11-01; all built and tested):**

- **D1/D2 supply options:** `models/supply.py` (`SupplyOption`, `SupplyOptionCompliance`), Planner candidates (`recovery/supply.py`, `boundary.py`, `trace.py`), Compliance adapter view (`compliance/boundary.py::supply_view`; PARTNER-01 reads the supplier, PARTNER-02 the sites). Insulin through the contract path: AC-02, AC-03, AC-23 (OPT-A recommended), `tests/regression/test_supply_contract.py`, fixture `tests/fixtures/insulin_options.json`.
- **D3:** `TtceRequest.shipment` is required; unknown cost cites the shipment fact.
- **D4:** `PlannerRequest.supply_option_list`; `no_candidates` has `cost_comparability = null` with no entry; REC-SELECT-01's null cites the list (`recovery/selection.py::no_candidates_cause`). AC-19 and EC-REC-01 pass.
- **D5:** recorded (spec §7.7 amended); `Run.dossier` is built in M8.
- **D6:** `models/audit.py::AuditEntry`, `DossierRequest.audit_history`, `dossier/builder.py::audit_section`, `with_audit_history`.
- Also: EC-DOS-04 cost note; AC-11, AC-15, AC-34, AC-43, EC-DOS-01, EC-DOS-02 cited (`tests/regression/test_m7_acceptance.py`).

**Open items for the owner:**

- An adapter (`profile_parameter`) supply option is evaluated, but its dossier claims are blocked (`DossierBlocked`): D1 kept `ClaimReferences` unchanged, so no reference kind cites a profile parameter. Fact-record options (user-entered or scenario input) are claimed normally.
- AC-43 reading: the recommendation's closure reaches every candidate's ranking keys and the rule results REC-SELECT-01 read (up to the selected candidate); every candidate's rule results are traced in the same run and linked from section 5.
- `inventory_units_per_day` as an extra permitted unit (P-06) is still unconfirmed.
- D-E2 stays open in general (fail closed); only its two M7 exceptions are resolved.
- 8E needs an owner decision on `changed_outputs` semantics (AC-29).

**M8 (complete 2026-11-01, branch `claude/trace-m8-workspace`), except the Should items (replay FR-WS-08, comparison appendix FR-WS-16), deferred:**

- 8B: simulated dataset `sim-network-v1`, `SimulatedDataAdapter`, `ReferenceData`, `DataRequest` (P-18), `EffectiveInputs`, analyzer `required_data`, `inputs.py`, `run(inputs, data)`.
- 8C: `Workspace` (ID = scenario ID, P-31), `Variant`, `create_workspace`, `create_variant` (≤ 10), `reset_variant`, `set_decision_variant` (`app/workspace/variants.py`).
- 8D: control catalog (`analyzers/transport_disruption/controls.py`), `validate_edits` with every contracts §8.5 rule (P-32, P-33), `resolve_effective_inputs` (re-derives edited derivations).
- 8E: `compute_changed_outputs` (AC-29 semantics), `compare` (`ComparisonView`).
- Run record: `Run` (with `source`), `make_run` (`app/workspace/runs.py`).
- Tests: `tests/regression/test_workspace.py` (AC-29, AC-31, AC-32, AC-35 to AC-39, AC-41, AC-42, EC-WS-01 to EC-WS-13 except EC-WS-05) through `tests/regression/workspace_session.py`, which plays the orchestrator.

**Open items for the owner:** `Workspace`, `Variant`, `ComparisonView` (and `Dossier`) carry no `source` yet; the M7 open items above (adapter supply-option citation; AC-43 reading; `inventory_units_per_day`; D-E2 in general).

**M9 (complete 2026-11-01, branch `claude/trace-m9-orchestrator`):** `app/orchestrator/` (state machine with P-41, production pipeline, every contracts §11.6 use case, approval guards in contract order, simulated execution, append-only audit, SQLite persistence with immutability triggers, per-decision and per-variant locks), `app/auth/` (demo users from the environment, in-memory 8-hour sessions), `app/models/decision.py`. Tests: `tests/orchestrator/` (AC-04 to AC-09, AC-18, AC-23 PENDING_APPROVAL part, AC-25, EC-DOS-03, EC-WS-07, FR-AUD-04, FR-SEN-14, FR-SEN-15). Approved: ADR-05/06/07/08, ADR-22 / P-41, ADR-23, ADR-31 / P-36, ADR-32, P-44.

**Open:** intake does not turn dataset records into adapter facts (a route-plan scenario states its shipment quantity and packaging); P-43 and C-07 status codes (M10).

**Phase 4 / M10 (complete 2026-11-01, branch `claude/trace-m10-api`):** `app/api/` (every Must endpoint of TD §7.2, thin handlers over the orchestrator, one error body and status table), `app/main.py` (lifespan start-up via `app/orchestrator/factory.py`, CORS), step 26 adapter facts for the affected shipment. Tests: `tests/api/test_api.py`, `tests/unit/test_main.py`. Approved: ADR-15, ADR-16 / P-42, ADR-17, ADR-20, ADR-33, P-15, P-37, P-43, C-07.

**Phase 5 / M11 (complete 2026-11-01, branch `claude/trace-phase5-build-interface`, with Phase 4 step 25):** `frontend/src/api/` (typed client, endpoints, hand-written types), `session/` (token in React state only), `lib/` (formatting, latest-request guard, debounce, Approve-enablement rules), `components/` (basis labels, SIMULATED badge, Why panel, inventory SVG chart, recovery options, compliance matrix), `screens/` (login, intake, disruption status, workspace, dossier and approval, audit trail). Sample scenarios are data in `frontend/public/examples/`. Tests: 17 Vitest logic tests; manual checklist `scripts/offline_smoke.md`. Approved: ADR-12, ADR-13, ADR-14, ADR-18, ADR-24, ADR-34.

## Your next task: Phase 6 (as the owner directs)

Ask the owner which roadmap step comes next, present its plan with recommended answers to its open decisions, and build only after approval.
