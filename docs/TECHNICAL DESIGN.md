# TRACE Technical Design

| Field | Value |
|-------|-------|
| Document | Implementation-ready technical design |
| Status | Draft for owner review. **No application code exists.** No test has been written or run. |
| Inputs | `CLAUDE.md`, `docs/PRODUCT_SPEC.md` ("spec"), `docs/ARCHITECTURE.md` ("architecture"), `docs/AGENT_CONTRACTS.md` ("contracts"), all read in full |
| Authority | `CLAUDE.md` governs engineering rules, calculation conventions, ranking rules, and golden values. The spec governs product behavior, requirements, models, and API capabilities. The architecture governs component boundaries. The contracts translate those into interfaces. This document only plans the implementation of those decisions. If it disagrees with a source document, the source document wins. |
| What this document adds | Module paths, class and function names, database schema, API wiring, test layout, configuration, roadmap, and a classification of every open decision. |

## How to read this document

| Marker | Meaning |
|--------|---------|
| **Confirmed** | Required by a source document. The source is cited. |
| **TD decision** | An implementation-level choice made here. Safe to adopt without changing any requirement, but listed in §18 so the owner can override it. |
| **Owner approval** | Needs a project-owner decision before the affected milestone is finished. Never treated as approved here. |
| **Deferred** | Outside the MVP. |

Function and class names are proposals. The contracts allow interface names to change during implementation (spec §6.4; contracts §0.2). Model names (`TracedValue`, `TtceRequest`, …) are the contracts' names and are kept.

---

## 1. Technical overview (A)

### 1.1 Stack

| Concern | Technology | Status |
|---------|-----------|--------|
| Backend runtime | Python 3.11+ | Confirmed (`CLAUDE.md` §11) |
| Web framework | FastAPI, served by uvicorn (one worker) | FastAPI/uvicorn confirmed; one worker is the TD-selected implementation of architecture ADR-08 (Recommended), not a source-confirmed requirement |
| Models and validation | Pydantic (v2 API) | Confirmed (spec §6.2) |
| Persistence | SQLite through Python's standard-library `sqlite3` | TD decision; architecture ADR-05 to ADR-07 remain **Recommended, pending owner approval** |
| Backend tests | pytest; FastAPI `TestClient` (needs the `httpx2` test dependency; Starlette deprecates `httpx` for `TestClient`) | Confirmed (pytest); `httpx2` is a TD decision |
| Frontend | React + TypeScript, built with Vite | Confirmed (`CLAUDE.md` §11) |
| Frontend tests | Vitest for logic only | Approved (owner, 2026-11-01; ADR-24) |
| Source control | GitHub | Confirmed |
| Optional | SAP Generative AI Hub client; SAP HANA Cloud client | Gated (§11); never installed by default |

No other frameworks, ORMs, queues, caches, state libraries, routing libraries, or chart libraries are planned (`CLAUDE.md` §1 rule 8).

### 1.2 Layers mapped to the architecture

| Architecture layer (§1.2) | Package(s) | Notes |
|---------------------------|-----------|-------|
| Presentation | `frontend/src/` | No calculation or approval authority |
| API | `backend/app/api/` (or `main.py`; §2.2) | Request parsing, auth dependencies, error mapping, one orchestrator call per route |
| Application | `backend/app/orchestrator/` | Use cases, state machine, pipeline, transactions, audit, provenance assembly, persistence |
| Domain components | `interpreter/`, `evidence/`, `router/`, `analyzers/`, `recovery/`, `compliance/`, `workspace/`, `dossier/`, `traces/` | Pure |
| Engines | `engines/ttce/`, `engines/stockout/` | Pure, reusable |
| Domain models | `models/` | Pydantic contracts from the contracts document |
| Infrastructure | `orchestrator/persistence/`, `adapters/`, `auth/`, `llm/`, `config.py` | Called only by the application layer (auth is also used by API dependencies) |

### 1.3 Functional core, imperative shell

- **Core:** every function in the domain and engine packages takes typed inputs, including injected `now` and IDs, and returns typed outputs. No I/O, clock reads, randomness, or global state (NFR-02).
- **Shell:** `DecisionOrchestrator` methods load records, call the core in spec §6.1 order, validate every boundary, assemble provenance, and commit records and audit entries in one SQLite transaction.

### 1.4 Local environment

One developer laptop, no network needed after dependencies are installed:

- the backend binds to `127.0.0.1`;
- the Vite dev server runs on its default port;
- data lives in one SQLite file plus read-only JSON data and config files;
- no SAP credentials are required (NFR-08).

---

## 2. Repository structure (B)

### 2.1 Proposed tree

This follows `CLAUDE.md` §11. Additions beyond it are marked **[addition]**, and each one is listed in §2.2.

```
trace/
├── CLAUDE.md
├── README.md                              # setup, offline demo, demo-auth + GDP + simulated-data disclaimers (FR-AUTH-01, NFR-14)
├── .env.example                           # variable names only (§12)
├── .gitignore                             # includes .env, *.sqlite3, .venv/, node_modules/
├── docs/
│   ├── PRODUCT_SPEC.md
│   ├── ARCHITECTURE.md
│   ├── AGENT_CONTRACTS.md
│   └── TECHNICAL_DESIGN.md
├── backend/
│   ├── requirements.txt                   # runtime: fastapi, uvicorn, pydantic
│   ├── requirements-dev.txt               # [addition] pytest, httpx2
│   ├── pytest.ini                         # [addition] markers: integration, genai_live
│   ├── app/
│   │   ├── main.py                        # create_app(): middleware, routers, startup checks
│   │   ├── config.py                      # [addition] Settings loaded from environment (§12)
│   │   ├── api/                           # [addition, owner approval: ADR-33] FastAPI routers
│   │   │   ├── errors.py                  # ContractError → HTTP mapping (§13)
│   │   │   ├── deps.py                    # session and approver dependencies
│   │   │   ├── auth_routes.py
│   │   │   ├── scenario_routes.py         # scenarios, clarifications, evidence, withdraw
│   │   │   ├── catalog_routes.py          # analyzers, datasets/network, health
│   │   │   ├── workspace_routes.py        # workspaces, variants, runs, compare
│   │   │   └── decision_routes.py         # decisions, dossier, approve, reject, execute, audit, explanation
│   │   ├── models/                        # contracts §1–§11 as Pydantic models
│   │   │   ├── common.py                  # enums, units, Money, ClientScenarioKey, Id
│   │   │   ├── provenance.py              # TracedValue, InputValue, InputRef, SupportingInput
│   │   │   ├── versions.py                # VersionSet
│   │   │   ├── errors.py                  # ContractError
│   │   │   ├── facts.py                   # Fact
│   │   │   ├── scenario.py                # ScenarioInput, Scenario, questions, answers, conflicts
│   │   │   ├── routing.py                 # AnalyzerRegistration, InputSchemaField, Control*, CoverageAssessment, RoutingDecision, CoverageReport
│   │   │   ├── network.py                 # Node, Segment, RouteProfile, Leg, Tcu, Carrier, CostItem, Disruption, WeatherCondition, Excursion, Quote, Shipment
│   │   │   ├── ttce.py                    # TtceRequest, TtceResult, TransportEstimate, LegTimeline, CostBreakdown, CostLine
│   │   │   ├── inventory.py               # ClockRequest, InventoryImpact, DayProjection, UnknownInventoryImpact
│   │   │   ├── planner.py                 # SupplyOption, PlannerRequest, PlannerResult, CandidateEvaluation
│   │   │   ├── compliance.py              # ComplianceRequest, ComplianceSubject, ComplianceResult, RuleResult
│   │   │   ├── evidence.py                # EvidenceInput, EvidenceRecord
│   │   │   ├── workspace.py               # Workspace, Variant, InputEdit, EffectiveInputs, Run, RunOutputs, ComparisonView, ReplayReport
│   │   │   ├── dossier.py                 # DossierRequest, Dossier, MaterialClaim, TraceEntry, DossierValidation
│   │   │   ├── decision.py                # Decision record, ExecutionContext
│   │   │   ├── audit.py                   # AuditEntry
│   │   │   └── api.py                     # request/response envelopes for routes
│   │   ├── interpreter/                   # Scenario Interpreter
│   │   │   ├── intake.py                  # interpret()
│   │   │   ├── answers.py                 # apply_answers()
│   │   │   ├── keywords.py                # suggest_type()
│   │   │   ├── missing.py                 # find_missing_inputs(), find_conflicts()
│   │   │   ├── derivations.py             # apply_derivations()
│   │   │   ├── questions.py               # build_questions() from templates
│   │   │   └── config/keyword_table_v1.json
│   │   ├── evidence/                      # Evidence Manager
│   │   │   ├── validation.py              # validate_new(), validate_verification(), validate_links()
│   │   │   └── basis.py                   # compute_basis()
│   │   ├── router/
│   │   │   ├── registry.py                # AnalyzerRegistry, build_production_registry()
│   │   │   └── routing.py                 # route(), build_coverage_report()
│   │   ├── analyzers/
│   │   │   ├── base.py                    # ScenarioAnalyzer Protocol (contracts §3.4)
│   │   │   └── transport_disruption/
│   │   │       ├── analyzer.py            # TransportDisruptionAnalyzer
│   │   │       ├── schema.py              # input schema (spec §10.4)
│   │   │       ├── controls.py            # control catalog (spec §10.9)
│   │   │       ├── coverage.py            # assess_coverage(), conflict checks (ADR-29)
│   │   │       ├── required_data.py       # required_data()
│   │   │       ├── run.py                 # run(): TTCE → Stock-out Clock → Recovery Planner
│   │   │       └── dossier_content.py     # claims for dossier sections 3 and 4
│   │   ├── engines/
│   │   │   ├── ttce/
│   │   │   │   ├── rules.py               # rule IDs, versions "ttce-time-v1", "ttce-cost-v1", "ttce-quote-v1"
│   │   │   │   ├── timeline.py            # TT-00 … TT-10
│   │   │   │   ├── cost.py                # TC-01 … TC-05
│   │   │   │   ├── quotes.py              # TQ-01 … TQ-03
│   │   │   │   ├── estimate.py            # _run_kernel(), statuses, preconditions
│   │   │   │   ├── trace.py               # ttce_trace_drafts(): TT, TC, TQ drafts and their read sets
│   │   │   │   └── boundary.py            # to_kernel_request(), run_ttce_request(), ttce_result()
│   │   │   └── stockout/
│   │   │       ├── rules.py               # rule IDs CLK-01 … CLK-08, version "clock-v1"
│   │   │       ├── clock.py               # numerical kernel (private result)
│   │   │       ├── trace.py               # clock_trace_drafts(): CLK-01 … CLK-08 drafts and their read sets
│   │   │       └── boundary.py            # run_clock_request(), inventory_impact(), unknown_inventory_impact()
│   │   ├── recovery/
│   │   │   ├── rules.py                   # rule IDs REC-RANK-01 … 07, REC-SELECT-01, version "recovery-planner-v1"
│   │   │   ├── trace.py                   # planner_trace_drafts(): REC-RANK drafts and the candidates' Clock
│   │   │   ├── boundary.py                # run_planner_request(), planner_result()
│   │   │   ├── candidates.py              # build_candidates()
│   │   │   ├── evaluate.py                # evaluate_candidate()
│   │   │   └── ranking.py                 # rank_candidates() — six keys
│   │   ├── compliance/
│   │   │   ├── framework.py               # load_rule_pack(), select_rule_packs(), evaluate()
│   │   │   ├── gdp_rules.py               # the nine rule functions
│   │   │   ├── rules.py                   # CMP-AGG-01, version "compliance-engine-v1"; rule_pack_table()
│   │   │   ├── trace.py                   # compliance_trace_drafts(): GDP-* and CMP-AGG-01 drafts
│   │   │   ├── boundary.py                # run_compliance_request(), compliance_results()
│   │   │   └── rule_packs/gdp_cold_chain_demo_v2.json
│   │   ├── workspace/
│   │   │   ├── variants.py                # create_workspace(), create_variant(), reset_variant()
│   │   │   ├── edits.py                   # validate_edits()
│   │   │   ├── effective_inputs.py        # resolve_effective_inputs()
│   │   │   ├── diff.py                    # compute_changed_outputs()
│   │   │   ├── compare.py                 # compare()
│   │   │   └── replay.py                  # replay() — Should (FR-WS-08)
│   │   ├── traces/
│   │   │   └── builder.py                 # TraceBuilder
│   │   ├── dossier/
│   │   │   ├── builder.py                 # build_dossier()
│   │   │   ├── validator.py               # validate_dossier()
│   │   │   ├── canonical.py               # canonical_json(), compute_dossier_version()
│   │   │   └── templates.py               # rationale and "Not available" templates
│   │   ├── orchestrator/
│   │   │   ├── service.py                 # DecisionOrchestrator (use cases, contracts §11.6)
│   │   │   ├── state_machine.py           # transition table (spec §7.8)
│   │   │   ├── pipeline.py                # run_pipeline() (contracts §11.5)
│   │   │   ├── recommendation.py          # calls recovery/selection.py (REC-SELECT-01, M7 batch 7B-6)
│   │   │   ├── approval.py                # approval guard sequence (contracts §11.6)
│   │   │   ├── provenance.py              # [addition] source/basis assembly (C-10 rules; uses models.propagate_source)
│   │   │   ├── audit.py                   # AuditWriter: builds AuditEntry rows
│   │   │   ├── locks.py                   # per-decision and per-variant locks
│   │   │   └── persistence/               # [addition] repository layer (only the orchestrator imports it)
│   │   │       ├── schema.sql
│   │   │       ├── db.py                  # connection factory, PRAGMAs, transaction()
│   │   │       └── repositories.py        # typed load/insert/guarded-update functions
│   │   ├── auth/
│   │   │   ├── users.py                   # load demo users from environment
│   │   │   └── sessions.py                # SessionStore (in memory)
│   │   ├── llm/                           # optional, disabled by default
│   │   │   ├── client.py                  # LlmClient Protocol; DisabledLlmClient
│   │   │   ├── validators.py              # FR-LLM-08 validators
│   │   │   └── templates.py               # deterministic explanation template
│   │   ├── adapters/
│   │   │   ├── base.py                    # DataAdapter Protocol
│   │   │   └── simulated.py               # SimulatedDataAdapter
│   │   └── data/simulated/sim-network-v1/ # manifest.json + JSON entity files (§3.14)
│   └── tests/                             # layout in §14.1
│       └── fixtures/                      # insulin and TF-1 scenario inputs and variant edits
├── frontend/
│   ├── package.json, tsconfig.json, vite.config.ts, index.html
│   └── src/                               # layout in §10.1
└── scripts/                               # [addition] check_no_fixture_refs.py (AC-20), offline_smoke.md checklist
```

### 2.2 Layout changes that need approval

| Change | Why | Status |
|--------|-----|--------|
| `app/api/` routers instead of all routes in `main.py` | 28 endpoint rows in §7.2. One file would become hard to review. `main.py` keeps app creation. | **Owner approval** (architecture ADR-33). The fallback (everything in `main.py`) works unchanged. |
| `app/config.py` | One typed place for environment settings | TD decision (architecture §16.1 already recommends it) |
| `orchestrator/persistence/` | Keeps "only the orchestrator persists" visible in the layout (architecture §16.1) | TD decision |
| `orchestrator/provenance.py` | Resolves the approved `source` assignment in the application layer and passes it as typed input to the component that constructs each output model (contracts §1.6 item 7); never patches existing models | TD decision; see §5.3 |
| `requirements-dev.txt`, `pytest.ini`, `scripts/` | Separate test-only dependencies; test markers; the AC-20 check | TD decision |

---

## 3. Backend module design (C)

Every module below is pure unless marked **shell**. "Contract" refers to `AGENT_CONTRACTS.md` sections.

### 3.1 Scenario Interpreter: `app/interpreter/`

| Item | Design |
|------|--------|
| Contract | §2 (`interpret`, `apply_answers`), §1.7 `Fact` |
| Functions | `interpret(req: InterpretRequest) -> InterpretResult`; `apply_answers(req: ApplyAnswersRequest) -> InterpretResult`; helpers `suggest_type(text, keyword_table)`, `apply_derivations(facts, schema, now, ids)`, `find_missing_inputs(scenario, schemas, coverage_findings)`, `find_conflicts(facts, adapter_facts, coverage_findings)`, `build_questions(missing, conflicts, templates, ids)` |
| Inputs and outputs | As contracts §2.3 and §2.4. Injected `now`, `actor_id`, and an ID generator. |
| Depends on | `models/`; the analyzer schemas and keyword table, passed in by the orchestrator |
| Validation | Description or facts required (`SCENARIO_INPUT_EMPTY`). Fact types and units checked against schemas (`FIELD_INVALID`). Unmapped names stored with `mapping_status = "unmapped"`. Assumption rationale required. No numeric or entity extraction from text offline (FR-SEN-06). `name: value` parsing (FR-SEN-07) is **not built in the MVP**: it is Should, and P-49 is open. |
| Derivation traces | `interpreter/rules.py` (`SEN-DER-01`, `sen-derivation-v1`, `DERIVATION_RULE_TABLE`, owner `scenario-interpreter`) and `interpreter/trace.py` (`derivation_trace_drafts(facts, *, prefix)`, `derived_inputs(facts, entries, *, prefix)`, `derivation_input_sources`): one entry per active derived fact at `/derived_inputs/<name>`, parents first; a derived parent is read through its own entry. The interpreter never derives from a derived fact, so such chains are not produced in practice; they are supported and tested at the trace layer only. Refuses (`DerivationTraceError`) missing or superseded parents, non-integer parents, a value that is not the sum, supporting inputs that do not list exactly the parents under `SEN-DER-01`, two active derived facts with one name, and cycles (owner decision 2026-10-31; M7 batch 7C). |
| Tests | EC-SEN-01 to EC-SEN-15; AC-22; type-confirmation question options (FR-RTE-02); `unit/interpreter/test_derivation_trace.py` |

### 3.2 Analyzer Router: `app/router/`

| Item | Design |
|------|--------|
| Contract | §3.3, §3.5, §3.7; analyzer interface §3.4 |
| Classes and functions | `AnalyzerRegistry(analyzers: list[ScenarioAnalyzer], recognized_types)` with `get()`, `registrations() -> list[AnalyzerRegistration]`. `build_production_registry() -> AnalyzerRegistry`: explicit list `[TransportDisruptionAnalyzer()]` (architecture ADR-28). `route(req: RouteRequest) -> RoutingDecision`. `build_coverage_report(...) -> CoverageReport`. |
| Depends on | `analyzers/base.py`, `models/` |
| Validation | Routing only for `declared` or `confirmed` types. Every analyzer is asked, and registry order cannot change the outcome. No closest-match fallback. An analyzer exception becomes `ANALYZER_FAILED`. |
| Tests | EC-RTE-01 to EC-RTE-08; AC-21; AC-24 (stub registry); a registry-order independence test |

### 3.3 Evidence Manager: `app/evidence/`

| Item | Design |
|------|--------|
| Contract | §9 |
| Functions | `validate_new(inp: EvidenceInput, *, actor_id, now, origin: Literal["client", "adapter"], existing_ids) -> EvidenceRecord \| list[ContractError]`; `validate_verification(record, existing_verifications, ctx) -> VerificationEvent \| ContractError`; `validate_links(ids, known_ids) -> list[ContractError]`; `compute_basis(own_basis, linked: list[EvidenceRecord]) -> Basis` |
| Validation | Required fields, the locator-or-reason rule, unknown times never defaulted, simulated evidence never verifiable, links to unknown IDs rejected. Server fields are never read from the client (P-47 decides whether to reject or ignore). |
| Open | P-34, P-35, P-36 (ADR-31), P-37, P-38, P-39, P-47, P-48. `compute_basis` implements only the two established rows of contracts §9.5 and raises `PendingSpecificationError` for the simulated-only and superseded cases until those items are decided. |
| Tests | EC-EVD-01 to EC-EVD-07; AC-25; AC-49 |

### 3.4 Simulation Workspace: `app/workspace/`

| Item | Design |
|------|--------|
| Contract | §8 |
| Functions | `create_workspace(scenario, ids) -> (Workspace, Variant)`; `create_variant(workspace, source, name, ids)`; `validate_edits(variant, edits, evaluated_controls, reference_data, input_schema, decision_state) -> EffectiveInputs \| list[ContractError]`; `resolve_effective_inputs(baseline_facts, overrides, evidence) -> EffectiveInputs`; `reset_variant(variant)`; `compute_changed_outputs(prev: RunOutputs \| None, new: RunOutputs) -> list[str]`; `compare(runs: list[Run]) -> ComparisonView`; `replay(run, current_versions)` (Should) |
| Validation | Contracts §8.5 in full, including the exact delay-table rules: capacity without a capacity table → `DELAY_TABLE_MISSING`; weather on an element with no weather table → `DELAY_TABLE_MISSING`; weather where the table lacks a (mode, condition) entry → accepted. Limit of 10 variants. Baseline immutable (error code P-33). Decision variant locked after approval. |
| Tests | EC-WS-01 to EC-WS-13 (EC-WS-05 is Should); AC-29, AC-38, AC-39, AC-41, AC-42 |

### 3.5 TTCE: `app/engines/ttce/` (§6.1)

### 3.6 Stock-out Clock: `app/engines/stockout/clock.py` (§6.2)

### 3.7 Recovery Planner: `app/recovery/` (§6.3)

### 3.8 Compliance Engine: `app/compliance/` (§6.4)

### 3.9 Dossier Builder and Validator: `app/dossier/` (§6.5)

### 3.10 Decision Orchestrator: `app/orchestrator/` (shell)

| Item | Design |
|------|--------|
| Contract | §11 |
| Class | `DecisionOrchestrator(settings, db, adapter, registry, rule_packs, keyword_table, sessions, llm_client, clock, id_generator)`. Every public method is one use case from contracts §11.6 and returns a typed result or raises `DomainError(ContractError)`. |
| Modules | `state_machine.py`: `ALLOWED_TRANSITIONS: frozenset[tuple[DecisionState, DecisionState]]` and `check_transition(from, to)`. `pipeline.py`: `run_pipeline(...)` (§5.2). `recommendation.py`: `select_recommendation(candidates, compliance_results)`. `approval.py`: `check_approval_guards(...)`, the eight checks in contracts order. `locks.py`: `LockRegistry`. `provenance.py`: §5.3. `audit.py`: §13.3. |
| Validation | Every component output is re-validated as a Pydantic model at the boundary. Every transition is checked against the table. Every write goes through one transaction (§8). |
| Tests | EC-ORC-01 to EC-ORC-09; AC-04 to AC-09, AC-16, AC-25; state-machine exhaustive test (every pair not in the table is refused and audited) |

### 3.11 Calculation trace: `app/traces/builder.py`

| Item | Design |
|------|--------|
| Contract | §10.4 `TraceEntry`; FR-TRC-01 to FR-TRC-05 |
| Functions | Pure (owner decisions 2026-10-31: T-1, L-2, REG-1). Engine trace mappers return `TraceDraft`s with absolute output pointers; the caller supplies the prefix, so engines never depend on the layout. `build_trace(drafts, *, rule_versions, input_sources) -> Trace` assigns pointer-derived trace IDs (`trace_id_for`: `rt-` plus 32 hex digits of SHA-256 of the `output_ref`) and propagated sources, in draft order. `traced_value`, `echo_value`, and `placeholder_value` build the run-output values. `traces/registry.py::compose_rule_versions(tables, *, versions)` builds the per-run rule-version registry from the components' `RuleTable`s. Engines never persist. |
| Layout | `models/output_layout.py`: pointer builders, the position catalogue (traced, alias, echo, intermediate, placeholder), and the presentation-order functions (contracts §8.3). |
| Validation | `traces/positions.py::validate_run_trace(outputs_json, trace)`: every traced position has its entry, every entry produces a catalogued traced position, and aliases, echoes, intermediate values, and placeholders follow their rules (FR-TRC-04, AC-1). `validate_trace_coverage(outputs, entries)` remains for trace-ID lookups. Output references are RFC 6901 JSON Pointers (P-07, approved). |
| Rule IDs | All defined: `TT`/`TC`/`TQ` (`engines/ttce/rules.py`), `CLK-01` to `CLK-08` with `clock-v1` (`engines/stockout/rules.py`; C-08 resolved 2026-10-31), `REC-RANK-01` to `REC-RANK-06` and `REC-SELECT-01` with `recovery-planner-v1` (`recovery/rules.py`; C-11 resolved 2026-10-31), `GDP` (rule pack). Each module also maps its rules to the outputs they produce. |
| Tests | EC-TRC-01; AC-43 |

### 3.12 Audit Log: `app/orchestrator/audit.py` + `audit_entries` table

| Item | Design |
|------|--------|
| Contract | §11.7; FR-AUD-01 to FR-AUD-06 |
| Class | `AuditWriter.entry(ctx, action, previous_state, new_state, input_summary, output_summary, **refs) -> AuditEntryRow`. Rows are inserted by the repository inside the caller's transaction. |
| Rules | Append-only (database triggers, §8.3). Summaries are built from allow-listed fields, never from raw request bodies, so no secrets or tokens appear (FR-AUD-05). Action names follow the proposed vocabulary in §13.3 (P-44). |
| Tests | Append-only trigger test; audit-failure injection (§14.4); FR-AUD-01 coverage test per use case |

### 3.13 Demo authentication: `app/auth/` (§9)

### 3.14 Data adapters: `app/adapters/`

| Item | Design |
|------|--------|
| Contract | architecture ARCH-07; contracts §3.4 `required_data`, `ReferenceData` |
| Protocol | `DataAdapter` with `name`, `dataset_version()`, `load(requests: list[DataRequest]) -> ReferenceData`, and lookup helpers: `list_network()`, `products()`, `route_profiles(origin, destination)`, `supply_options(product_id)`, `evidence_fixtures()` |
| `SimulatedDataAdapter` | Loads `data/simulated/sim-network-v1/*.json` once at start-up, validates each file against `models/network.py`, and stamps every value with `basis = "simulated"` and `source = "simulated"` (established, contracts §1.6 item 5). Read-only. |
| Failure | A missing or invalid dataset file stops start-up with a clear error. `/health` is unreachable in that case, which is fail-closed. |
| Tests | Dataset schema validation; deterministic load; `/datasets/network` labels every record simulated |

### 3.15 Optional LLM adapter: `app/llm/`

| Item | Design |
|------|--------|
| Contract | §11.8; FR-LLM-01 to FR-LLM-09 |
| Protocol | `LlmClient.complete(prompt_parts, timeout_s) -> LlmText`. `DisabledLlmClient` always reports "unavailable". A real client exists only after gated milestone G1 (§11). |
| Validators | `validate_proposal(span, value, input_text)`, `validate_summary(text, cited_ids, attached_evidence)`, `validate_explanation(text, dossier)`, exactly as FR-LLM-08 |
| Fallback | `templates.render_explanation(dossier)`, labelled "Template explanation" |
| Isolation | Never imported by engines or domain components (§5.4). All calls occur outside `run_pipeline`. The implemented trigger in this design is `DecisionOrchestrator.generate_explanation`; no proposal/summary endpoint or trigger is defined yet (P-45, architecture ADR-21). |
| Scope | Plain-language explanations, optional fact proposals (FR-LLM-06), and optional evidence summaries (FR-LLM-07) are all described by the Product Spec. Proposals and summaries remain deferred until G1 is verified and P-45 / ADR-21 is resolved; they are not MVP blockers and must never enter the deterministic run pipeline. |
| Tests | EC-LLM-01 to EC-LLM-07 with a mocked client; AC-10; a "disabled by default" test; proposal/summary tests only when their triggers are approved and implemented |

---

## 4. Contract-to-implementation mapping (D)

| Component | Contract section | Implementation module | Main methods | Input models | Output models | Required tests |
|-----------|------------------|----------------------|--------------|--------------|---------------|----------------|
| Enums and units | §1.1, §1.2 | `models/common.py` | — | — | `Basis`, `Source`, `DecisionState`, `ScenarioType`, `EstimateStatus`, `ModeClass`, `LegMode`, …; `Day`, `Hours`, `Money`, `Id`, `ClientScenarioKey` | `ClientScenarioKey` is client-supplied and distinct from server-generated `Id`; P-46 format remains open |
| Provenance values | §1.3 | `models/provenance.py` | validators on `TracedValue` and `InputValue` | — | `TracedValue[T]`, `InputValue[T]`, `InputRef`, `SupportingInput` | Field-specific `null_meaning` table enforcement; `unknown_reason` iff basis unknown; non-empty `supporting_inputs` iff derived; `basis_summary` for derived |
| Versions | §1.4 | `models/versions.py` | — | — | `VersionSet` | Required on runs, dossiers, routing, relevant audit entries |
| Errors | §1.5, §12 | `models/errors.py`, `api/errors.py` | `to_http(err)` | — | `ContractError` | Code → status table (§13.2) |
| Record `source`/`basis` | §1.6 | `orchestrator/provenance.py`, with shared pure helpers in `models/provenance.py` where useful | `resolve_source(record_kind, origin) -> Source`; pass the resolved `Source` as typed input/context to the component constructing the record | typed origin/context | `Source` values on validated models | AC-11 (C-10 decided; D-E2 open; §5.3) |
| Fact | §1.7 | `models/facts.py` | validators | — | `Fact` | `derived_from` iff extraction derived; `supporting_inputs` iff basis derived |
| Scenario Interpreter | §2 | `interpreter/` | `interpret`, `apply_answers` | `InterpretRequest`, `ApplyAnswersRequest`, `ScenarioInput` | `InterpretResult`, `Scenario`, `ClarificationQuestion` | EC-SEN-*, AC-22 |
| Analyzer interface | §3.4 | `analyzers/base.py` | Protocol members | `Scenario`, `EffectiveInputs`, `ReferenceData` | `CoverageAssessment`, `list[EvaluatedControl]`, `AnalyzerRunOutput`, `list[MaterialClaim]` | Stub-analyzer conformance (AC-24) |
| Analyzer Router | §3.3, §3.5 | `router/` | `route`, `build_production_registry` | `RouteRequest` | `RoutingDecision`, `CoverageReport`, `AnalyzerRegistration` | EC-RTE-*, AC-21, AC-24 |
| transport_disruption | §3.6 | `analyzers/transport_disruption/` | `assess_coverage`, `control_catalog`, `required_data`, `run`, `dossier_content` | as above | `AnalyzerRunOutput` | AC-04, AC-19, AC-26 to AC-38, AC-46 to AC-48 |
| TTCE | §4 | `engines/ttce/` | `run_ttce_request`, `ttce_trace_drafts`, `ttce_result` | `TtceRequest` | `TtceResult`, `TransportEstimate` | EC-TTC-*, AC-26, AC-27, AC-34 to AC-37 |
| Stock-out Clock | §5 | `engines/stockout/` | `run_clock_request`, `clock_trace_drafts`, `inventory_impact` | `ClockRequest` | `InventoryImpact` (`UnknownInventoryImpact` built by callers) | EC-CLK-*, AC-01, AC-17 |
| Recovery Planner | §6 | `recovery/` | `run_planner_request`, `planner_trace_drafts`, `planner_result` (transport candidates) | `PlannerRequest`, `SupplyOption` | `PlannerResult`, `CandidateEvaluation` | AC-02, AC-28, EC-REC-* |
| Compliance Engine | §7 | `compliance/` | `run_compliance_request`, `compliance_trace_drafts`, `compliance_results` (transport subjects) | `ComplianceRequest`, `ComplianceSubject` | `list[ComplianceResult]`, `RuleResult` | AC-03, AC-30 to AC-33, EC-GDP-* |
| Simulation Workspace | §8 | `workspace/` | §3.4 functions | `InputEdit`, `Variant`, `Run` | `EffectiveInputs`, `Run`, `ComparisonView`, `ReplayReport` | EC-WS-*, AC-39, AC-41, AC-42 |
| Evidence Manager | §9 | `evidence/` | §3.3 functions | `EvidenceInput` plus trusted server context (`origin`, `actor_id`, `now`, existing IDs) | `EvidenceRecord`, `Basis` | EC-EVD-*, AC-25, AC-49 |
| Dossier | §10 | `dossier/` | `build_dossier`, `validate_dossier`, `compute_dossier_version` | `DossierRequest` | `Dossier`, `MaterialClaim`, `TraceEntry`, `DossierValidation` | EC-DOS-*, AC-23 |
| Orchestrator | §11 | `orchestrator/` | §7 use cases | API request models | Decision record, `Run`, `Dossier`, `AuditEntry` | EC-ORC-*, AC-04 to AC-09 |

**Still pending or ambiguous in the models** (all listed in §18). The `TracedValue` and `null_meaning` structure is approved (P-05). Open: version strings (P-08); `required_group` (P-17); supply-option compliance attributes (P-25); dossier on every run (C-02). (P-51, C-10, and C-08 resolved 2026-10-31.)

---

## 5. Cross-cutting implementation rules

### 5.1 Model conventions

- `models/` uses Pydantic v2 with `model_config = ConfigDict(extra="forbid", frozen=True)` for every contract model. Extra client fields are rejected, and models cannot be mutated after validation. TD decision. P-47 may relax `extra` for `EvidenceInput` if the owner chooses "ignore".
- Integers only for quantities, money, hours, and °C (`CLAUDE.md` §4.2). No `float` fields in any contract model.
- Every model exposes `model_dump(mode="json")`. `dossier/canonical.py` defines the canonical JSON used for hashing (§6.5).

### 5.2 Run pipeline (`orchestrator/pipeline.py`)

`run_pipeline(ctx, decision, variant, edits | None) -> PipelineResult` follows contracts §11.5 exactly:

1. `workspace.validate_edits`; on errors, raise `DomainError` with nothing persisted except the rejection audit.
2. `workspace.resolve_effective_inputs`, with `evidence.compute_basis` for every linked input.
3. `adapter.load(analyzer.required_data(...))`.
4. `analyzer.run(effective_inputs, reference_data)` → `AnalyzerRunOutput`.
5. `compliance.evaluate(...)` with the analyzer's rule-pack selection and the current config.
6. `recommendation.select_recommendation(...)`.
7. `dossier.build_dossier(...)`, then `dossier.validate_dossier(...)`, then `compute_dossier_version(...)`.
8. `workspace.compute_changed_outputs(previous_run_outputs, new_outputs)`.
9. `provenance.assemble_run(...)` (§5.3).
10. Return a `PipelineResult`. **The caller persists**, inside one transaction, the variant overrides, the run, its projections, the decision pointers (decision variant only), and the audit entries.

The pipeline itself never writes. It is called with the per-variant lock held (§8.5).

### 5.3 Provenance assembly and source assignment (C-10, resolved 2026-10-31)

- **Rules** (spec §7.1; contracts §1.6): direct source for data entering TRACE (a simulated fixture stays `simulated`); propagated source for every derived value and every computed or assembled record, including `Scenario`, `Workspace`, and `Variant`; `supporting_inputs` are the complete data dependencies; configuration is excluded; `trace_workflow` only on workflow-only records with no data lineage.
- **Implementation:** `models/provenance.py::propagate_source` is the one replaceable rule. Components compute the propagated source from the `InputValue`/`TracedValue` sources they already receive and include it when they construct their output model. `TracedValue`, `InputValue`, `TraceEntry`, and `MaterialClaim` reject `trace_workflow`.
- **Still forbidden:** incomplete or placeholder models, `model_construct`, mutating frozen models, optional `source`.
- **D-E2 (open):** whether an unknown result can have no contributing data inputs. Recorded finding: every inspected M2–M5 unknown-producing path reads at least one data input (`tests/regression/test_unknown_inputs.py`). This is not a universal guarantee; D-E2 is revisited when the M8 analyzer's unknown-producing paths exist. Meanwhile `propagate_source` fails closed on an empty input set, and no source is invented. D-E2 does not block independent M7 work. The two exceptions found in M7 are resolved: no-shipment cost (D3: the shipment is required with a route plan, "unknown" accepted) and no-candidate Planner results (D4: the declared supply-option list is an input; cost comparability is `null` with no entry), owner decisions 2026-11-01. SAP precedence also fails closed (separate decision).
- **Guard:** `tests/contract/test_trace_workflow_restriction.py` requires every source-bearing contract model either to reject `trace_workflow` or to be one of the approved workflow-only records.

### 5.4 Dependency enforcement

`tests/architecture/test_imports.py` (architecture ADR-27, TD decision) asserts:

- `engines/` imports only `models/` and the standard library;
- domain packages never import `orchestrator/`, `adapters/`, `llm/`, `api/`, `fastapi`, or `sqlite3`;
- only `orchestrator/` imports `orchestrator/persistence/`, `adapters/`, and `llm/`.

`scripts/check_no_fixture_refs.py` (AC-20) scans `backend/app/**/*.py` and `frontend/src/**` for fixture IDs, names, and golden values. The JSON data under `data/simulated/` is excluded, because fixtures are data (spec §4.1).

---

## 6. Deterministic engine design (F)

All formulas are taken unchanged from spec §8, §9, and §10.7–§10.8, and `CLAUDE.md` §3–§6. This section only places them in functions.

### 6.1 TTCE: `app/engines/ttce/`

| Function | Rules | Notes |
|----------|-------|-------|
| `leg_travel_hours(leg) -> Hours \| Unknown` | TT-00 | `travel_hours` or `ceil(distance_km / planning_speed_kmh)`; otherwise unknown with "missing travel time" |
| `apply_closures(t, element_ids, disruptions) -> int \| Unknown` | TT-01, TT-05 | Loop until no window applies. An unknown-duration closure that has started → unknown, naming the element. |
| `apply_capacity(t, element, disruptions, table) -> int \| Unknown` | TT-02, TT-06 | Threshold lookup; `not_estimable` → unknown |
| `apply_weather(t, leg_mode, element, conditions, table) -> (int, note \| None)` | TT-03 | Entry → add hours; no entry → 0 hours plus a "not modelled" note. Elements without a table never reach here (precondition). |
| `build_timeline(profile, ready_day, …) -> TimelineResult` | TT-01 to TT-10 | Legs in order; per-leg adjustments by rule ID; `T`; `A = ready_day + ceil(T/24)`; arrival hour offset; TCU usage. Partial-timeline shape is P-22 (TD decision: known legs filled, then stop). |
| `charge_quantities(shipment) -> ChargeQuantities \| Unknown` | TC-01 | pallets, gross kg, containers, 1 shipment |
| `line_amount(item, quantities, referenced) -> Money \| Unknown` | TC-02 | `round_half_up(base × bp / 10,000)` |
| `item_applies(item, leg_start_t, disruptions) -> bool` | TC-03 | Includes started unknown-duration closures |
| `change_fee_line(profile, is_current_plan)` | TC-04 | Listed "not applied: current plan" |
| `total_cost(lines) -> TracedValue[Money]` | TC-05 | Unknown if any applicable rate is unknown, quantities are unknown, or currencies are mixed |
| `apply_quote(estimate, quote, analysis_day=1) -> estimate` | TQ-01 to TQ-03 | Window inclusivity is P-23 (owner approval) |
| `run_ttce_request(req: TtceRequest)`, `ttce_trace_drafts(req, result, *, prefix)`, `ttce_result(req, result, entries, *, prefix)` (`boundary.py`, `trace.py`; M7 batch 7B-4) | All, plus spec §9.5 statuses; FR-TRC-01, FR-TRC-03 | Filters by `mode_class`; `excluded`, `unavailable`, `transit_unknown`, `cost_unknown`, `estimated`; fixed exclusion list; output ordered by `profile_id` (P-21, TD decision) |

**Preconditions** (contracts §4.6) are checked at entry. A violation raises `TtcePreconditionViolated`.

**Golden tests:** TF-1 V1 (T 90/430/552/864/888, *A* 5/19/24/37/38, SUEZ wait 264 h at TT-01, costs 1,367,500 / 1,060,000 / 640,000 / 516,000 / 450,000 cents), and V2 to V14 values from spec §11.2.

### 6.2 Stock-out Clock: `app/engines/stockout/clock.py`

| Function | Spec rule | Notes |
|----------|-----------|-------|
| `run_clock_request(req: ClockRequest) -> _ClockResult \| list[ContractError]` (`boundary.py`) | Spec §8, §8.1, §8.2; FR-CLK-01 to FR-CLK-09 | Runs the kernel on a validated request |
| `clock_trace_drafts(req, result, *, prefix) -> list[TraceDraft]` (`trace.py`) | FR-TRC-01, FR-TRC-03 | One draft per output, listing exactly the inputs the kernel reads for it (contracts §5.4) |
| `inventory_impact(req, result, entries, *, prefix) -> InventoryImpact` (`boundary.py`) | Contracts §5.4 | Each value carries its entry's provenance; the record source is propagated over every input |
| `_daily_projection(...)` | §8 end-of-day rule, start-of-day receipts, no carry-forward | Ignores receipts with day ≥ *A* (listed in `ignored_receipts`) |
| `_days_of_cover(opening, demand)` | `floor(opening / demand)`; `null` + `unbounded` when demand is 0 | Independent of horizon |
| `_breach_and_stockout(...)` | Strictly below safety stock; first day with unmet demand | `does_not_occur` or `empty_horizon` |
| `_required_quantities(...)` | `S(d)`, `K(d)`; `max(0, max …)`; needed-by first positive day | Empty horizon → 0 with `empty_horizon` needed-by days |
| `_prevents_and_maintains(...)` | `S(d) ≤ 0` / `K(d) ≤ 0` on every horizon day | |

Integers only. *A* must be ≥ 1 and known (contracts §5.2). Callers build `UnknownInventoryImpact`.

**Golden tests:** insulin (days of cover 10, breach Day 9, stock-out Day 11, last fully covered Day 10, 1 uncovered day, 420 unmet, 420 by Day 11, 1,260 by Day 9); EC-CLK-01 to EC-CLK-16; TF-1 baseline (*A* 38: breach Day 11, stock-out Day 13, unmet 12,500, 12,500 by Day 13, 13,500 by Day 11); the insulin demand-500 what-if.

**Rule IDs:** `CLK-01` to `CLK-08`, version `clock-v1`, in `engines/stockout/rules.py`, with `CLOCK_RULE_OUTPUTS` mapping each rule to its kernel outputs (C-08 resolved 2026-10-31). Traces are built with `traces/builder.py::build_trace` from `clock_trace_drafts` (M7 batch 7B-2).

### 6.3 Recovery Planner: `app/recovery/`

| Function | Rule | Notes |
|----------|------|-------|
| `build_candidates(estimates, supply_options) -> list[CandidateDraft]` | FR-REC-01 | Candidate ID = `profile_id` or `option_id` (P-26, TD decision); a duplicate raises `PLANNER_DUPLICATE_CANDIDATE_ID` |
| `evaluate_candidate(draft, baseline_arrival, inventory, receipts, trace) -> CandidateEvaluation` | FR-REC-02, FR-REC-03 | Alternative: Clock with its own *A*. Supply option: Clock with baseline *A* plus a receipt. Unknown arrival → not evaluable. |
| `cost_comparability(candidates) -> CostComparability` | Spec §9.4 | More than one currency → all costs unknown for ranking, plus the fixed note |
| `rank_candidates(evaluations, comparability) -> list[CandidateEvaluation]` | FR-REC-04, FR-REC-05; `CLAUDE.md` §5 | Sort key: `(not k1, not k2, k3, k4, (k5 is unknown, k5), k6)`, with `k6` compared by Unicode code point (P-27, owner-confirmed 2026-10-31). Non-evaluable candidates get `rank = None`. Ranking-key values are recorded in the trace. |
| `run_planner_request(req)`, `planner_trace_drafts(req, result, profiles, *, prefix, ttce_prefix)`, `planner_result(req, result, entries, sources, *, prefix, ttce_prefix)` (`boundary.py`, `trace.py`; M7 batch 7B-5) | Orchestrates the above for transport candidates; REC-RANK-01 to 07 traces | Transport alternatives and supply options (D1); `no_candidates` has a null cost comparability and no entry (D4) |

**Recommendation preparation:** the Planner stops at ranking. `orchestrator/recommendation.py` chooses the highest-ranked candidate with `compliant = true` after compliance (FR-ORC-03).

**Rule IDs:** `recovery/rules.py` defines `REC-RANK-01` to `REC-RANK-06` (mapped by `RANKING_RULE_KEYS` to `k1` … `k6`, in precedence order), `REC-SELECT-01` (the recommendation rule applied after compliance), and `RECOVERY_PLANNER_VERSION = "recovery-planner-v1"`, recorded as `VersionSet.recovery_planner_version` (C-11 resolved 2026-10-31).

**Golden tests:**
- insulin: B 1, A 2, C 3, recommended OPT-A; at demand 500, recommended OPT-A with `prevents_stockout = false`;
- TF-1 V1: AIR, SEAAIR, RAIL, CAPE, SUEZ;
- V2: SUEZ 4, CAPE 5;
- V12: SEAAIR, RAIL, CAPE, SUEZ, with AIR excluded.

### 6.4 Compliance Engine: `app/compliance/`

| Function | Rule | Notes |
|----------|------|-------|
| `load_rule_pack(path) -> RulePackConfig` | FR-CMP-01, FR-GDP-05 | JSON (P-28, TD decision). Invalid → `RULE_PACK_UNAVAILABLE`. |
| `select_rule_packs(analyzer_selection, regulatory_profile)` | FR-CMP-01, FR-TRN-06 | `gdp_cold_chain` → `gdp_cold_chain_demo` v2. No override input exists (FR-CMP-03). |
| `gdp_rules.temp_01(subject, cfg) … trace_01(subject, cfg)` | The nine rules (contracts §7.5) | Each returns `RuleResult(rule_id, passed, reason)`. Missing data → `passed = False, reason = "insufficient_data"`. Boundaries inclusive (EC-GDP-03, EC-GDP-05). |
| `run_compliance_request(req)`, `compliance_trace_drafts(req, results, *, prefix, ttce_prefix)`, `compliance_results(req, results, entries, *, prefix)` (`boundary.py`, `trace.py`; M7 batch 7B-6) | FR-GDP-02, FR-GDP-03, FR-CMP-05; FR-TRC-01 | All nine rules for every candidate, every run; `compliant` only if all applicable rules pass (applicability is P-30); GDP-* and CMP-AGG-01 traces |

The same `evaluate` is used for server-side re-evaluation at approval with the current config (EC-ORC-09).

**Blocked inputs:**
- Supply-option attribute names (P-25, C-05) block AC-03 (insulin OPT-B).
- Partner-qualification source (C-03) affects `GDP-PARTNER-01`.
- `rule_set_version` is recorded beside the pack version and identifies the thresholds a GDP trace entry lists as `config` inputs (C-09, approved).

Transport-alternative rules (TF-1) are not blocked by P-25.

**Golden tests:**
- AC-03 (nine results; OPT-B fails only `GDP-PARTNER-01`);
- AC-30 (SUEZ, 1,272 h > 1,200 h);
- AC-31 (AIR, 138 h > 120 h);
- AC-32 (RAIL `GDP-TEMP-04`);
- AC-33 (all fail `GDP-TEMP-04`).

### 6.5 Dossier Builder and Validator: `app/dossier/`

| Function | Rule | Notes |
|----------|------|-------|
| `build_dossier(req: DossierRequest, *, resolve) -> Dossier` (`builder.py`; M7) | Spec §7.7; FR-DOS-01, FR-DOS-04 to FR-DOS-06, FR-DOS-10 | Ten sections; template rationale; "Not available" with reason; section 8 lists assumptions, unverified evidence, limitations, the spec §9.7 TTCE limitations, excluded cost items, the GDP demo thresholds as illustrative assumptions, and the simulated notice. `resolve` is `traces/closure.py::closure_resolver(entries)`, injected because `dossier` does not import `traces`. Sections 3 and 4 claims come from the analyzer (`transport_dossier_claims`). Raises `DossierBlocked` instead of inventing provenance (a derived value with no trace entry). Section 10 is "Not available" until M9. |
| `validate_dossier(d, *, resolve, known, trace_gaps, recovery, compliance) -> DossierValidation` (`validator.py`; M7) | FR-DOS-02, FR-DOS-03, FR-DOS-04, FR-DOS-10, FR-TRC-04 | Missing basis; unresolved references; derived claims without trace references; derived claims without claim-level `supporting_inputs`; values carried with `basis = "unknown"`; missing or malformed sections (`missing_section`) and a recommendation other than the highest-ranked compliant candidate (`invalid_recommendation`), both owner-approved codes (contracts §10.5, 2026-10-31). Trace coverage is computed in `traces/builder.py`; the orchestrator maps its gaps to `missing_trace`, because `dossier` does not import `traces`. |
| `canonical_json(obj) -> bytes` | FR-DOS-07; ADR-09A | UTF-8, recursively sorted keys, no insignificant whitespace, floats rejected (never coerced), list order preserved (architecture §7.6; **confirmed by the owner**) |
| `compute_dossier_version(d) -> str` | FR-DOS-07; scope ADR-09B / C-01 (**resolved**) | SHA-256 of `canonical_json(hash_view(d))`. `hash_view` is the only place that defines scope (§18 C-01). **Owner-confirmed scope:** sections 1–9 and the model and dataset versions, excluding run and variant IDs, timestamps, section 10, LLM narrative, and the `dossier_version` field inside section 9, since a hash cannot contain itself. Built in M7 (`canonical.py::hash_view`, `compute_dossier_version`). |

**Tests:** EC-DOS-01 to EC-DOS-04; AC-23; reset reproduces the baseline version (AC-39, EC-WS-10), enabled by the C-01 / ADR-09B scope; identical-input determinism (AC-15).

---

## 7. API design (G)

### 7.1 Conventions

- **Routing:** routers live in `app/api/` (ADR-33 pending). Each handler parses the request, resolves the session, calls **one** orchestrator method, and returns its typed result. No business logic in handlers.
- **Synchronous handlers:** `def`, not `async def` (architecture ADR-17, Recommended). Work is short, CPU-bound, and uses blocking `sqlite3`.
- **Auth dependencies:** `require_session` on every route except `POST /auth/demo-login` and `GET /health` (FR-AUTH-07). `require_approver` on approve, reject, and execute (FR-AUTH-06).
- **Success codes** are TD decisions; the spec does not specify them. `201` when a new resource is created (scenario, variant, evidence). `200` otherwise, including the idempotent replay of an identical scenario (FR-SEN-14).
- **Errors** use the format in §13.1. Statuses follow §13.2.

### 7.2 Endpoints

"Any" means any valid session. Audit action names are the proposed vocabulary (P-44, §13.3).

| # | Method and path | Auth | Request → Response | Success | Errors | Orchestrator method | Persisted side effects | Audit actions |
|---|-----------------|------|--------------------|---------|--------|---------------------|------------------------|---------------|
| 1 | `POST /auth/demo-login` | None | `{user_id, password}` → `{token, user_id, role}` | 200 | 401 (generic message) | `login` (via `auth`) | Session in memory only | `auth.login_succeeded` / `auth.login_failed` (user ID only) |
| 2 | `POST /auth/logout` | Any | — → `{}` | 200 | 401 | `logout` | Session removed | `auth.logout` |
| 3 | `GET /auth/me` | Any | — → `{user_id, role, auth_mode: "demo"}` | 200 | 401 | — (auth only) | None | None |
| 4 | `POST /scenarios` | Any | `ScenarioInput` → `ScenarioView` (scenario, state, questions or coverage report, workspace and first run when routed) | 201 / 200 replay | 422 `SCENARIO_INPUT_EMPTY`, `FIELD_INVALID`; 409 `IDEMPOTENCY_CONFLICT`, `OPEN_DECISION_EXISTS`; 500 | `submit_scenario` | Scenario, facts, questions, decision; on routing: workspace, baseline variant, first run | `scenario.submitted`, `intake.facts_recorded`, `clarification.questions_raised`, `routing.decided`, `state.transitioned`, `workspace.created`, `run.created`, `dossier.versioned`; on rejection `scenario.input_rejected` |
| 5 | `GET /scenarios/{id}` | Any | — → `ScenarioView` | 200 | 404 (P-42) | `get_scenario` | None | None |
| 6 | `POST /scenarios/{id}/clarifications` | Any | `{answers, confirmations, type_confirmation}` → `ScenarioView` | 200 | 422 `ASSUMPTION_RATIONALE_REQUIRED`, `FIELD_INVALID`, unknown question (P-15); 409 `INVALID_TRANSITION` | `submit_clarifications` | Answers, facts; state change; possibly workspace and first run | `clarification.answered`, plus the #4 routing actions when routed |
| 7 | `POST /scenarios/{id}/evidence` | Any | `EvidenceInput` → `EvidenceRecord` | 201 | 422 `FIELD_INVALID`, `UNKNOWN_EVIDENCE` | `add_evidence` | Evidence record | `evidence.added` |
| 8 | `POST /evidence/{id}/verify` | Any | — → `EvidenceRecord` (effective status) | 200 | 404; 422/409 for simulated evidence (P-37) | `verify_evidence` | Verification event; a new decision-variant run if linked (FR-EVD-07) | `evidence.verified`, `run.created`, `dossier.versioned` |
| 9 | `POST /scenarios/{id}/withdraw` | Any | `{reason}` → `ScenarioView` | 200 | 422 empty reason; 409 `INVALID_TRANSITION` | `withdraw_scenario` | Withdrawal record; state → `WITHDRAWN` | `scenario.withdrawn`, `state.transitioned` |
| 10 | `GET /analyzers` | Any | — → `list[AnalyzerRegistration]` | 200 | — | `list_analyzers` | None | None |
| 11 | `GET /datasets/network` | Any | — → network view, labelled simulated, with dataset version | 200 | — | `get_network_dataset` | None | None |
| 12 | `GET /workspaces/{id}` | Any | — → `WorkspaceView` (variants, decision variant, evaluated controls) | 200 | 404 | `get_workspace` | None | None |
| 13 | `POST /workspaces/{id}/variants` | Any | `{source_variant_id, name}` → `{variant, run}` | 201 | 422 `VARIANT_LIMIT_EXCEEDED`; 404 | `create_variant` | Variant + its first run | `variant.created`, `run.created` |
| 14 | `PATCH /workspaces/{id}/variants/{vid}` | Any | `{edits: list[InputEdit]}` → `Run` | 200 | 422 per contracts §8.5; 409 `VARIANT_LOCKED`; baseline edit (P-33) | `edit_variant` | Variant overrides + run; decision pointers if decision variant | `variant.edited`, `run.created`, `dossier.versioned`; on rejection `variant.edit_rejected` |
| 15 | `POST /workspaces/{id}/variants/{vid}/reset` | Any | — → `Run` | 200 | 409 `VARIANT_LOCKED` | `reset_variant` | Overrides cleared + run | `variant.reset`, `run.created` |
| 16 | `GET /runs/{run_id}` | Any | — → `Run` | 200 | 404 | `get_run` | None | None |
| 17 | `GET /workspaces/{id}/compare?variants=a,b[,c,d]` | Any | — → `ComparisonView` | 200 | 422 outside 2–4 | `compare_variants` | None | None |
| 18 | `POST /decisions/{id}/decision-variant` | Any (ADR-32) | `{variant_id}` → decision view | 200 | 409 `VARIANT_LOCKED`, `INVALID_TRANSITION` | `set_decision_variant` | Decision pointer + run if needed | `decision_variant.changed`, `dossier.versioned` |
| 19 | `GET /decisions/{id}` | Any | — → decision view | 200 | 404 | `get_decision` | None | None |
| 20 | `GET /decisions/{id}/dossier` | Any | — → `Dossier` (current) | 200 | 404; 409 if no valid dossier yet | `get_dossier` | None | None |
| 21 | `POST /decisions/{id}/approve` | **Approver** | `{candidate_id, dossier_version, comment?, acknowledgements?}` → decision view | 200 | 401, 403, 409 `STALE_DOSSIER_VERSION` / `CONCURRENT_MODIFICATION` / `INVALID_TRANSITION`, 403 or 422 `CANDIDATE_NOT_COMPLIANT` (C-07), 422 `ACKNOWLEDGEMENT_REQUIRED` | `approve` | Approval record; state → `APPROVED`; variant locked | `approval.granted` / `approval.refused`, `state.transitioned` |
| 22 | `POST /decisions/{id}/reject` | **Approver** | `{reason}` → decision view | 200 | 401, 403, 422, 409 | `reject` | Rejection record; state → `REJECTED` | `rejection.recorded`, `state.transitioned` |
| 23 | `POST /decisions/{id}/execute` | **Approver** | — → decision view | 200 | 401, 403, 409 `INVALID_TRANSITION` | `execute` | Execution record (`source = simulated`); state → `EXECUTED_SIMULATED`; no external call | `execution.simulated`, `state.transitioned` |
| 24 | `GET /decisions/{id}/audit` | Any | — → `list[AuditEntry]` | 200 | 404 | `get_audit` | None | None |
| 25 | `POST /decisions/{id}/explanation` | Any | — → `{text, label, authoritative: false}` | 200 | — (fallback, never an error) | `generate_explanation` | Audit only | `llm.output` / `llm.fallback_used` |
| 26 | `GET /health` | None | — → FR-API-19 fields | 200 | — | `health` | None | None |
| 27 | `GET /workspaces/{id}/variants/{vid}/runs` | Any | — → `list[RunSummary]` | 200 | 404 | `list_runs` | None | None — **Should** |
| 28 | `POST /runs/{run_id}/replay` | Any | — → `ReplayReport` | 200 | 404 | `replay_run` | None (original never changed) | `run.replayed` — **Should** |

Rows 25, 27, and 28 are Optional or Should and are not needed for MVP acceptance. Every other row is Must.

### 7.3 Validation behavior

- **Schema errors:** FastAPI/Pydantic errors become 422 `FIELD_INVALID` naming the first offending field (§13.1).
- **Domain errors:** raised by core components as `ContractError` and mapped by `api/errors.py`.
- **Identity:** request bodies never contain user, role, or approver fields. Identity and role come only from the session (FR-AUTH-06), and `extra="forbid"` rejects attempts to send them.
- **Tokens:** never read from the query string (EC-AUTH-10).
- **Responses:** `response_model` is used on every route, so FR-API-20 fields cannot be dropped. Every response record carries its `source` per §5.3 (C-10 decided; D-E2 open, non-blocking).

---

## 8. Persistence and database design (H)

### 8.1 Recommendation

**SQLite via the standard-library `sqlite3` module, one local file** (`TRACE_DB_PATH`), with the audit log in the same database. This is a TD recommendation implementing architecture ADR-05 to ADR-07. **ADR-05, ADR-06, and ADR-07 remain Recommended until the project owner approves them.**

Why:

- no new dependency or service;
- ACID transactions let state, runs, and audit entries commit together (FR-AUD-04, FR-ORC-09);
- triggers enforce immutability;
- an in-memory database (`:memory:`) works for tests (NFR-10).

SAP HANA Cloud is **not** the primary database (§11).

**Connection settings** (TD decision):

- `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`;
- one connection per orchestrator use case;
- writes use `BEGIN IMMEDIATE`, so write transactions are serialized at the database level.

### 8.2 Tables

JSON columns hold canonical `model_dump(mode="json")` output of the contract models. Queryable fields are duplicated into typed columns. All IDs are `TEXT`.

| Table | Columns (key ones) | Keys and relationships | Mutability |
|-------|--------------------|------------------------|------------|
| `schema_version` | `version INTEGER` | — | Migration bookkeeping |
| `scenarios` | `scenario_id` (client key), `input_hash`, `scenario_type`, `scenario_subtype`, `type_status`, `description`, `scenario_json`, `created_by`, `created_at` | PK `scenario_id` | `type_status`, type, and `scenario_json` change only through audited intake and clarification use cases |
| `facts` | `fact_id`, `scenario_id`, `name`, `extraction_method`, `confirmation`, `basis`, `source`, `fact_json`, `entered_by`, `entered_at` | PK `fact_id`; FK `scenario_id`; index `(scenario_id, name)` | **Insert only** |
| `fact_supersessions` | `fact_id`, `superseded_by`, `at` | PK `fact_id`; FKs to `facts` | Insert only (architecture ADR-30); `superseded_by` is derived on read |
| `clarification_questions` | `question_id`, `scenario_id`, `question_json`, `raised_at` | PK; FK `scenario_id` | Insert only |
| `clarification_answers` | `answer_id`, `question_id`, `answer_json`, `answered_by`, `answered_at` | PK; FK `question_id` | Insert only |
| `evidence_records` | `evidence_id`, `scenario_id`, `source_type`, `supersedes`, `source`, `record_json`, `recorded_by`, `recorded_at` | PK; FK `scenario_id`; FK `supersedes` → `evidence_records` | **Insert only** |
| `evidence_verifications` | `verification_id`, `evidence_id`, `verified_by`, `verified_at` | PK; FK `evidence_id`; unique `evidence_id` | Insert only. Pending ADR-31 / P-36; if the owner prefers a status column, this table is replaced. |
| `decisions` | `decision_id` (= `scenario_id`), `state`, `affected_shipment_id`, `analyzer_id`, `analyzer_version`, `workspace_id`, `decision_variant_id`, `current_run_id`, `current_dossier_version`, `recommended_candidate_id`, `row_version`, `updated_at` | PK; FK `decision_id` → `scenarios`; **partial unique index** on `affected_shipment_id` where state ∉ {`REJECTED`, `EXECUTED_SIMULATED`, `WITHDRAWN`} (FR-SEN-15) | Guarded updates only (§8.4) |
| `workspaces` | `workspace_id`, `scenario_id`, `baseline_variant_id`, `created_at` | PK; unique FK `scenario_id` | Insert only. `workspace_id` value pending ADR-11 / P-31. The decision variant lives on `decisions`. |
| `variants` | `variant_id`, `workspace_id`, `name`, `parent_variant_id`, `is_baseline`, `locked`, `overrides_json`, `created_by`, `created_at`, `row_version` | PK; FK `workspace_id`; index `workspace_id` | Baseline immutable (trigger). Others: guarded updates of `overrides_json` and `locked`. History is preserved in runs. |
| `runs` | `run_id`, `variant_id`, `sequence`, `versions_json`, `input_snapshot_json`, `outputs_json`, `trace_json`, `changed_outputs_json`, `dossier_version`, `created_by`, `created_at`, `replay_of` | PK; FK `variant_id`; **unique `(variant_id, sequence)`** | **Immutable** (trigger) |
| `run_candidates` | `run_id`, `candidate_id`, `candidate_kind`, `rank`, `evaluable`, `status`, `candidate_json` | PK `(run_id, candidate_id)`; FK `run_id` | Immutable projection for comparison queries |
| `run_compliance_results` | `run_id`, `candidate_id`, `compliant`, `rule_pack_id`, `rule_pack_version`, `rule_set_version`, `result_json` | PK `(run_id, candidate_id)`; FK `(run_id, candidate_id)` | Immutable |
| `dossiers` | `run_id`, `dossier_version`, `hash_scope_version`, `valid`, `dossier_json` | PK `run_id`; FK `run_id`; index `dossier_version` | Immutable. Which runs have a row is C-02 / ADR-26. |
| `approvals` | `decision_id`, `candidate_id`, `dossier_version`, `approver_id`, `comment`, `acknowledgements_json`, `approved_at` | PK `decision_id`; FK | Insert once |
| `rejections`, `executions`, `withdrawals` | `decision_id`, actor, reason (where applicable), timestamp; `executions.source = 'simulated'` | PK `decision_id` | Insert once |
| `audit_entries` | `audit_id INTEGER PRIMARY KEY AUTOINCREMENT`, `timestamp`, `decision_id` (nullable, no FK), `actor`, `action`, `previous_state`, `new_state`, `input_summary`, `output_summary`, `rule_set_version`, `analyzer_id`, `analyzer_version`, `variant_id`, `run_id`, `dossier_version`, `source`, `authoritative`, `model_name` | PK `audit_id`; index `(decision_id, audit_id)` | **Append only** (trigger) |

`audit_entries.decision_id` has no foreign key, because refused scenario inputs and logins may have no stored decision (architecture §8.6).

### 8.3 Immutability constraints

`schema.sql` defines `BEFORE UPDATE` and `BEFORE DELETE` triggers that `RAISE(ABORT, 'immutable')` on these tables:

- `facts`, `fact_supersessions`, `clarification_questions`, `clarification_answers`;
- `evidence_records`, `evidence_verifications`;
- `workspaces`, `runs`, `run_candidates`, `run_compliance_results`, `dossiers`;
- `approvals`, `rejections`, `executions`, `withdrawals`;
- `audit_entries`.

A trigger also rejects updates to `variants` rows where `is_baseline = 1`. The repository exposes no update or delete function for these tables.

### 8.4 Transactions and atomicity

| Concern | Design |
|---------|--------|
| One use case, one transaction | `with db.transaction() as tx:` opens `BEGIN IMMEDIATE`. Inside, the orchestrator re-reads state, re-checks guards, writes records **and all audit entries**, then commits. Any exception → `ROLLBACK`. |
| Atomic state transitions | `UPDATE decisions SET state=?, …, row_version=row_version+1 WHERE decision_id=? AND state=? AND row_version=?`. `rowcount == 0` → `CONCURRENT_MODIFICATION` (409). |
| Atomic run + audit | Run, projections, dossier row, variant override update, decision pointer update (decision variant only), and audit rows in the same transaction (contracts §11.5 step 9) |
| Stale dossier rejection | Inside the approval transaction: `decisions.current_dossier_version` must equal the request's `dossier_version`, else `STALE_DOSSIER_VERSION` (409). The final guarded `UPDATE` also includes `current_dossier_version = ?`. |
| Approve/reject concurrency | Per-decision lock (§8.5), plus `BEGIN IMMEDIATE`, plus the guarded update: exactly one wins (FR-ORC-09, EC-ORC-06) |
| Audit-write failure | An audit insert failure raises inside the transaction, so everything rolls back, and the API returns 500 `AUDIT_WRITE_FAILED` (FR-AUD-04). A redacted line goes to the process log. No retry. |
| Refusal auditing | The main transaction is abandoned; a second, audit-only transaction records the refusal. If that also fails → 500. Nothing else was committed. |
| Idempotency | `scenarios.input_hash` = SHA-256 of the canonical `ScenarioInput`. Same key and hash → return stored (200). Same key, different hash → 409 (FR-SEN-14). |

### 8.5 Locks and process model

- One uvicorn worker (architecture ADR-08, Recommended).
- `LockRegistry` holds `threading.Lock` objects keyed by `variant_id` and `decision_id`, created on demand.
- Edits, resets, and decision-variant runs take both the variant lock and the decision lock. Approve, reject, and execute take the decision lock. Lock order is decision, then variant, to avoid deadlock.
- The pure pipeline runs while holding the locks but **outside** the write transaction. The transaction is opened only for the final writes, so the database write lock is held briefly.

### 8.6 Demo session store and persistence

- `auth/sessions.py` keeps `token → (user_id, role, expires_at)` in a dict guarded by a lock. It is never written to SQLite (FR-AUTH-04).
- A restart clears all sessions while persisted decisions remain. Users simply sign in again.
- Login, logout, and refused-authorization audit entries are written by the orchestrator through the normal audit path (FR-AUTH-08).

### 8.7 Repository responsibilities

`orchestrator/persistence/repositories.py` exposes typed functions only, for example:

- `insert_scenario`, `insert_facts`, `insert_run_bundle(tx, run, candidates, compliance, dossier)`;
- `update_decision_guarded(tx, …)`, `insert_audit(tx, entry)`;
- `load_decision`, `load_current_run`, `next_run_sequence(tx, variant_id)`.

It contains no business rules. It is imported only by `orchestrator/` (§5.4).

---

## 9. Authentication and security (J)

| Item | Implementation | Source |
|------|----------------|--------|
| User loading | `auth/users.py`: parse `TRACE_DEMO_USERS` (`id:role,…`); read `TRACE_DEMO_PASSWORD_<USER_ID>`. Invalid or missing → no one can sign in. No approver → approve, reject, and execute unavailable. `/health` reports `auth_configured` without listing users. | FR-AUTH-02, FR-AUTH-09 |
| Password check | `hmac.compare_digest` on UTF-8 bytes; the same generic 401 for unknown user or wrong password | FR-AUTH-03 |
| Token | `secrets.token_urlsafe(32)` (32 random bytes), opaque | FR-AUTH-03 |
| Session store | In memory; expiry = login time + 8 hours (fixed, not configurable); logout deletes the session | FR-AUTH-04 |
| Dependencies | `require_session`: parse `Authorization: Bearer <token>`; missing, malformed, unknown, or expired → 401. `require_approver`: role must be `approver` → else 403; the refusal is audited before any state is read for change. | FR-AUTH-06, FR-AUTH-07 |
| Frontend | Token held in React state only; never `localStorage`, `sessionStorage`, cookies, or URLs; reload → login | FR-AUTH-05 |
| Approval enforcement | Backend guards (contracts §11.6); the UI disables buttons for convenience only | FR-ORC-04, FR-UI-11 |
| Network | Bind `127.0.0.1`; `CORSMiddleware` with `allow_origins=[TRACE_CORS_ORIGIN]` and only `Authorization` and `Content-Type` headers | FR-AUTH-10 |
| Secrets | Only from the environment; `.env` git-ignored; a log filter redacts `Authorization` headers, `password` fields, and tokens | NFR-05, FR-AUD-05 |
| Label | "Demo authentication — not production security" on the login screen, next to the user badge, and in the README | FR-AUTH-01 |

---

## 10. Frontend technical design (I)

### 10.1 Structure

```
frontend/src/
├── main.tsx                     # mount <App/>
├── App.tsx                      # view-state navigation (ADR-13: no router library)
├── api/
│   ├── client.ts                # fetch wrapper: base URL, Bearer header, JSON, error mapping
│   ├── types.ts                 # hand-written TS types mirroring Pydantic models (ADR-34)
│   └── endpoints.ts             # one function per endpoint in §7.2
├── session/SessionContext.tsx   # token + user in memory only
├── lib/
│   ├── format.ts                # null_meaning → "None in horizon" / "Unbounded"; "Unknown"; inventory-unit labels; money from minor units
│   ├── latestRequest.ts         # per-variant request counter; ignore superseded responses
│   └── debounce.ts              # ≤ 400 ms
├── screens/
│   ├── LoginScreen.tsx
│   ├── IntakeScreen.tsx         # free text + schema-generated form + network selection
│   ├── ScenarioStatusScreen.tsx # clarification panel or coverage report
│   ├── WorkspaceScreen.tsx      # PRIMARY screen after routing
│   ├── DossierScreen.tsx        # dossier + approval/rejection/execute
│   └── AuditScreen.tsx
└── components/
    ├── common/   BasisLabel, SimulatedBadge, Disclaimers, ErrorBanner, LoadingState, ChangedHighlight
    ├── intake/   SchemaForm, NetworkPicker
    ├── clarify/  QuestionList, AnswerInput (value | unknown | assumption + rationale), ProposalConfirm
    ├── evidence/ EvidencePanel, EvidenceForm, VerifyButton
    ├── coverage/ CoverageReportView
    ├── workspace/ VariantTabs, ControlPanel, ControlField, AlternativesTable, AlternativeTimeline,
    │              InventoryChart (SVG, ADR-14), CompliancePanel, RecommendationPanel, CompareView, WhyPanel
    ├── dossier/  DossierSection, ClaimRow, ApprovalBar (Approve / Reject / Execute)
    └── audit/    AuditList
```

### 10.2 Behavior

| Concern | Design |
|---------|--------|
| Navigation | `App` holds `{view, scenarioId, decisionId, workspaceId}`. Views: login → intake → status → workspace (once `DETECTED`+) → dossier → audit. No deep links, and no scenario list (ADR-20 gap). |
| State management | React `useState`/`useReducer` plus `SessionContext`. No state library (ADR-12, approved 2026-11-01). |
| API client | `client.ts` maps the error body (§13.1) to `{status, code, field, message}`. A 401 clears the session and returns to login. |
| Form validation | Client-side checks for required fields and integer formats, for usability only. The server's 422 field errors are shown inline. Schema forms are generated from `GET /analyzers` (FR-UI-03). |
| Recalculation lifecycle | On control change: debounce (≤ 400 ms); mark outputs "recalculating"; PATCH; increment the per-variant counter; on response, apply only if it matches the latest counter; on 422/409, show the error, roll the control back to the stored value, and keep the last run as current (FR-WS-04, FR-WS-05, EC-WS-04). |
| Loading and errors | `LoadingState` replaces stale numbers. `ErrorBanner` shows the code and message, never stack traces. |
| Changed outputs | `changed_outputs` JSON Pointers (P-07) map to component keys; `ChangedHighlight` outlines them until the next edit (FR-WS-09). |
| Provenance labels | `BasisLabel` renders USER-PROVIDED, VERIFIED EVIDENCE, UNVERIFIED EVIDENCE, ASSUMPTION, SIMULATED, DERIVED, or UNKNOWN as text (FR-UI-07, FR-UI-16). "Why?" opens `WhyPanel` with the trace (FR-TRC-05). |
| Simulated indicators | A persistent `SimulatedBadge` when any displayed record has `source = simulated` (FR-UI-14; `trace_workflow` records never trigger it). SIMULATED ESTIMATE on derived values with simulated supporting inputs (spec §7.1). Disclaimers per FR-UI-15. |
| Controls | Rendered from the evaluated control catalog. Disabled controls show their reason, and deferred ones their label. Every enabled control maps to a backend input (FR-WS-12). |
| Authority | The frontend never computes estimates, rankings, compliance, recommendations, or dossier versions. Approve is enabled only for `approvable_candidate_ids` and the approver role, and shows the `dossier_version` (FR-UI-11). |

---

## 11. SAP technology integration strategy (K)

### 11.1 Principles

- The MVP runs fully offline with no SAP dependency (NFR-08). Every SAP item is an **optional enhancement** or **future scope**, behind a separate gated milestone.
- SAP access status is taken only from the source documents:
  - SAP AI Launchpad playground chat has been tested manually;
  - application-level SAP Generative AI Hub access, credentials, and connectivity are **not verified**;
  - SAP HANA Cloud access is **not verified**;
  - no other SAP product access is recorded.
- Provenance is never upgraded by hosting. Synthetic data loaded into SAP HANA Cloud is still simulated data and keeps `basis = "simulated"`. Its `source` would be `sap_hana_cloud` only if the owner rules that `source` means the hosting system; that interpretation belongs to the separate, open SAP source-precedence decision. Live ERP data must never be claimed.

### 11.2 Hackfest "agent" and "multi-agent" fit

- In TRACE, an agent is a component with a typed contract that collaborates through the orchestrator (spec §6.2). The **Scenario Planning Agent** is the user-facing combination of the Decision Orchestrator and the `transport_disruption` analyzer.
- The specialist agents are the Scenario Interpreter, Evidence Manager, Analyzer Router, TTCE, Stock-out Clock, Recovery Planner, Compliance Engine, and Dossier Builder.
- The multi-agent demonstration is the audited pipeline: the audit trail and "Why?" traces show each agent's contribution to a recommendation.
- This collaboration is deterministic. It does **not** depend on an LLM. The optional LLM assistant would be one more advisory agent with no decision authority.

### 11.3 Product evaluation

| Product | Business value to TRACE | Technical role | Access status (source documents) | Prerequisites | Scope | Offline fallback |
|---------|------------------------|----------------|----------------------------------|---------------|-------|------------------|
| SAP HANA Cloud | Real product, inventory, site, or supply-chain master data instead of simulated values | Read-only `HanaDataAdapter` behind `DataAdapter` (`adapters/hana.py`), using SAP's Python database client, installed only in G2 | Not verified | `CLAUDE.md` §10.3: confirmed instance access, credentials in env, standalone connection check, verified read access to the actual schema; then the SAP source-precedence decision for its records | Future (gated G2) | `SimulatedDataAdapter` (default) |
| SAP Generative AI Hub (SAP AI Core; managed through SAP AI Launchpad) | Plain-language explanations; optional fact proposals and evidence summaries | `LlmClient` implementation behind `TRACE_LLM_ENABLED`; FR-LLM-08 validators; never in the run pipeline | Playground chat tested manually; application-level API, credentials, and connectivity **not verified** | `CLAUDE.md` §10.2: confirmed access, env credentials, a standalone API connection check from the TRACE backend environment; endpoints for proposals and summaries still undefined (P-45, ADR-21) | Optional enhancement (gated G1) | `DisabledLlmClient` + template explanations (default) |
| SAP Business Application Studio | Convenient environment for SAP-specific artifacts if HANA or BTP work starts | Development tool only; not a runtime dependency | No access recorded | An account | Optional tool | Local VS Code / CLI workflow |
| SAP Build Work Zone | Business entry point to the prototype after deployment | Portal tile or launchpad link to the deployed frontend | No access recorded | A deployed, reachable TRACE instance and portal access | Future | Direct local URL |
| SAP Build | Possible workflow or approval front-end in future | None in the MVP. The React frontend is not redesigned for a low-code tool. Per the project brief, SAP Build Apps is not used as the base for a new standalone project; its lifecycle status is not verified here. | No access recorded | A concrete need that React cannot meet | Future (only with a concrete need) | React frontend |
| SAP Integrated Business Planning | TRACE's inventory impact and recovery options mirror supply-planning what-if analysis; a source of demand and supply plans | Conceptual alignment; possible future data adapter | No access recorded | Access, API selection, and provenance rules | Future touchpoint | Simulated demand and inventory |
| SAP Transportation Management | Freight agreements, routes, carriers, and bookings would replace simulated route profiles and rate cards (spec §9.8) | Conceptual alignment; possible future adapter | No access recorded | Access and API selection | Future touchpoint | `sim-network-v1` |
| SAP Ariba / SAP Business Network | Supplier qualification and collaboration data could inform `GDP-PARTNER-*` inputs and supply options | Conceptual alignment | No access recorded | Access; C-03 and P-25 resolved | Future touchpoint | Simulated partner flags |
| Joule supply chain agents | Comparable agent concept; TRACE's deterministic, audited agents could complement assistant-style agents | Conceptual alignment only | No access recorded | Access and an integration path | Future touchpoint | TRACE runs standalone |

No SAP dependency is added to `requirements.txt`. G1 and G2 add their clients in separate optional requirement files only when their gates pass.

---

## 12. Configuration and environment (L)

### 12.1 Settings model

`app/config.py` defines `Settings` (a frozen dataclass or Pydantic model) loaded once from `os.environ` at start-up. There is no `.env` parsing library: developers export variables from their shell (§15). Proposed names follow architecture ADR-35 and are a TD decision, pending owner approval.

| Variable | Default | Purpose | Status |
|----------|---------|---------|--------|
| `TRACE_ENV` | `local` | Label only | TD decision |
| `TRACE_HOST` | `127.0.0.1` | Bind address | Confirmed value (FR-AUTH-10); name TD |
| `TRACE_PORT` | `8000` | Port | TD |
| `TRACE_DB_PATH` | `./trace.sqlite3` | SQLite file | TD (ADR-05) |
| `TRACE_DATA_DIR` | `app/data/simulated/sim-network-v1` | Dataset directory | TD |
| `TRACE_CORS_ORIGIN` | `http://localhost:5173` | Allowed frontend origin | Required (FR-AUTH-10); name TD |
| `TRACE_DEMO_USERS` | none | `id:role,…` | Confirmed (FR-AUTH-02) |
| `TRACE_DEMO_PASSWORD_<USER_ID>` | none | Per-user password | Confirmed (FR-AUTH-02) |
| `TRACE_LLM_ENABLED` | `false` | Optional LLM | Confirmed (spec §4.2) |
| `TRACE_LLM_TIMEOUT_SECONDS` | `10` | LLM timeout | Required (FR-LLM-02); name TD |
| `TRACE_GENAI_*` | — | SAP Generative AI Hub connection | **Not defined until G1 verification** (`CLAUDE.md` §10.2) |
| `TRACE_HANA_*` | — | SAP HANA Cloud connection | **Not defined until G2 verification** (`CLAUDE.md` §10.3) |

### 12.2 `.env.example` (names only)

```
TRACE_ENV=
TRACE_HOST=
TRACE_PORT=
TRACE_DB_PATH=
TRACE_DATA_DIR=
TRACE_CORS_ORIGIN=
TRACE_DEMO_USERS=
# One line per user listed in TRACE_DEMO_USERS, e.g. TRACE_DEMO_PASSWORD_ALICE=
TRACE_LLM_ENABLED=
TRACE_LLM_TIMEOUT_SECONDS=
# SAP Generative AI Hub variables: added only after the G1 verification gate.
# SAP HANA Cloud variables: added only after the G2 verification gate.
```

Start-up validation: `TRACE_LLM_ENABLED=true` without G1 credentials logs a configuration warning and keeps the disabled client (EC-LLM-04).

---

## 13. Error handling, observability, and audit (M)

### 13.1 Error response format (TD decision; ADR-15 pending owner)

```json
{"error": {"code": "FIELD_INVALID", "message": "safety_stock must be a non-negative integer", "field": "safety_stock"}}
```

The body never contains stack traces, secrets, or tokens. FastAPI `RequestValidationError` is converted to this shape with code `FIELD_INVALID`.

### 13.2 Status mapping

Codes come from contracts §12. Statuses are from architecture §9.4 and contracts §12. The following are owner decisions and stay configurable in one mapping table in `api/errors.py`:

- `INVALID_TRANSITION`, `CANDIDATE_NOT_IN_DOSSIER`, `DOSSIER_INVALID` (P-43; preferred 409 / 422 / 422);
- `CANDIDATE_NOT_COMPLIANT` (C-07; preferred 422, since the actor is authorized and the request is semantically invalid);
- unknown IDs (P-42 / ADR-16; preferred 404);
- unknown question ID (P-15; preferred 422);
- simulated-evidence verification (P-37; preferred 422);
- baseline edit (P-33; preferred 409).

C-10 is decided (§5.3); D-E2 is open and fails closed. A path that would emit a record whose source is still undecided (D-E2, SAP precedence) must fail instead of guessing. No placeholder 500 path or invalid model is used to bypass the decision.

### 13.3 Audit events

Entry structure: contracts §11.7. Proposed action vocabulary (P-44, TD decision):

- **Auth:** `auth.login_succeeded`, `auth.login_failed`, `auth.logout`, `auth.refused`
- **Intake:** `scenario.submitted`, `scenario.input_rejected`, `scenario.withdrawn`, `intake.facts_recorded`, `clarification.questions_raised`, `clarification.answered`
- **Routing and state:** `routing.decided`, `state.transitioned`, `state.transition_refused`
- **Evidence:** `evidence.added`, `evidence.rejected`, `evidence.verified`
- **Workspace:** `workspace.created`, `variant.created`, `variant.edited`, `variant.edit_rejected`, `variant.reset`, `run.created`, `run.rejected`, `run.replayed` (Should)
- **Decision:** `decision_variant.changed`, `dossier.versioned`, `approval.granted`, `approval.refused`, `rejection.recorded`, `execution.simulated`
- **LLM:** `llm.output`, `llm.validation_failed`, `llm.fallback_used`

### 13.4 Observability and failure behavior

| Topic | Design |
|-------|--------|
| Boundary validation | Every component output is re-validated as its contract model in `pipeline.py`. A failure → contract violation → fail closed. |
| Trace storage | `runs.trace_json` (immutable) holds all `TraceEntry` rows. The recommendation chain run → candidate key values → rule results → selection rule is reconstructable from it and from `dossiers.dossier_version` (FR-TRC-02). |
| Pipeline logging | Standard `logging` with one line per step: use case, decision ID, variant ID, run ID, step, duration in ms, outcome. No payloads. |
| Rejected transitions | `state.transition_refused` audit entry plus a log line |
| Fail-closed | Any exception in validation, routing, estimation, compliance, dossier validation, approval, or audit → nothing committed; error returned (NFR-04) |
| Secret redaction | A `logging.Filter` masks `Authorization`, `password`, and `token` keys; summaries are built from allow-lists |
| Adapter failures | Dataset load failure stops start-up. A runtime adapter error → `ANALYZER_FAILED`-style fail-closed, audited. |
| LLM | Timeout (`TRACE_LLM_TIMEOUT_SECONDS`), error, or validation failure → template or "unavailable", audited, never blocking (FR-LLM-02, FR-LLM-05) |

---

## 14. Testing strategy (N)

No test has been written or run. This is the plan.

### 14.1 Backend layout

```
backend/tests/
├── conftest.py                 # in-memory DB, fixed clock, deterministic ID generator, network blocker
├── fixtures/                   # insulin_scenario.json, tf1_scenario.json, tf1_variants.json (V1–V14 edits)
├── unit/                       # one folder per package: models, interpreter, router, evidence, workspace,
│                               #   engines/ttce, engines/stockout, recovery, compliance, dossier, traces, auth, llm, adapters
├── contract/                   # Pydantic contract rules: null_meaning, unknown_reason, supporting_inputs, extra=forbid, enums
├── analyzers/                  # transport_disruption; stub analyzer + test registry (AC-24)
├── regression/                 # golden values (insulin, TF-1, EC-CLK-13..16)
├── persistence/                # schema, triggers, transactions, audit failure injection
├── orchestrator/               # state machine, approval guards, concurrency, pipeline
├── api/                        # TestClient: every endpoint, auth, authorization, error mapping, AC-11
├── e2e/                        # offline full flows (AC-16)
└── architecture/               # import rules (ADR-27), fixture-reference scan (AC-20)
```

Markers in `pytest.ini`: `integration` (HANA; skipped without credentials), `genai_live` (never run by default). No test calls a live service (NFR-10).

### 14.2 Golden-value regression mapping

| Fixture | Tests | Criteria |
|---------|-------|----------|
| Insulin baseline projection and metrics | `regression/test_insulin_clock.py` | AC-01 |
| Insulin options ranking (B, A, C; recommended A) | `regression/test_insulin_planner.py` | AC-02 |
| Insulin compliance (nine results; OPT-B fails only PARTNER-01) | `regression/test_insulin_compliance.py` | AC-03 (**blocked by P-25/C-05**) |
| Insulin demand-500 what-if | `regression/test_insulin_whatif.py` | AC-38 |
| EC-CLK-13 to EC-CLK-16 | `regression/test_receipt_aware.py` | AC-17 |
| TF-1 V1 transit, arrival, TCU usage, costs, ranks, baseline impact | `regression/test_tf1_v1.py` | AC-26, AC-27, AC-28 |
| TF-1 V2–V14 | `regression/test_tf1_variants.py` (one parametrized case per variant) | AC-29 to AC-37, AC-41, AC-46 to AC-48 |
| Runtime scenario (opening 3,000, demand 250 …) | `regression/test_runtime_scenario.py` | AC-19 |

Expected values are written in the test code (`CLAUDE.md` §13: golden values are tests, not comments).

### 14.3 Required proofs

| Proof | Test |
|-------|------|
| Works with no external network | `conftest.network_blocker` patches `socket.socket.connect` to raise; `e2e/test_offline_flows.py` runs the AC-16 flows under it |
| LLM disabled by default | `unit/llm/test_defaults.py`: default settings construct `DisabledLlmClient`; explanation returns the template |
| Unsupported scenarios give no recommendation | AC-21; EC-RTE-01, EC-RTE-02, EC-RTE-07 |
| Invalid controls rejected | AC-42; EC-WS-02, EC-TTC-12, EC-TTC-12a |
| Non-compliant candidates cannot be approved | AC-05; EC-ORC-01, EC-ORC-02, EC-ORC-09 |
| Stale dossiers cannot be approved | AC-25; EC-DOS-03, EC-WS-07 |
| Unapproved actions cannot execute | AC-08; EC-ORC-05 |
| Runs are immutable | `persistence/test_triggers.py` (update and delete raise); no repository update functions |
| Each workspace change recalculates dependents | AC-29 to AC-38, AC-42 (`changed_outputs` exact sets) |
| Simulated data never shown as live | AC-45; `api/test_provenance.py`; frontend `SimulatedBadge` logic test |
| State machine | `orchestrator/test_state_machine.py`: every allowed transition, and every disallowed pair refused and audited |
| Audit failure | `persistence/test_audit_failure.py`: injected insert failure → nothing committed, 500 |
| Concurrency | `orchestrator/test_concurrency.py`: two threads approve simultaneously → exactly one 200, one 409 (EC-ORC-06) |
| Authentication and authorization | EC-AUTH-01 to EC-AUTH-10; AC-09; AC-18 |
| Performance | AC-44 (100 edits, p95 ≤ 500 ms), marked so it can be run on demand |

### 14.4 Frontend tests (Vitest; ADR-24 approved)

Logic only:

- `lib/format.test.ts`: null meanings, Unknown, units, money;
- `lib/latestRequest.test.ts`: superseded responses ignored;
- `api/client.test.ts`: error mapping, 401 handling;
- the SimulatedBadge condition;
- Approve-enablement logic.

End-to-end through the browser is covered by a scripted manual checklist (`scripts/offline_smoke.md`) that follows spec §12. Adding a browser automation tool is not planned.

---

## 15. Local development workflow (O)

```bash
# 1. Python environment
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt -r backend/requirements-dev.txt

# 2. Frontend dependencies
cd frontend && npm install && cd ..

# 3. Environment (names from .env.example; values chosen locally, never committed)
cp .env.example .env            # then edit values
set -a; . ./.env; set +a        # export into the current shell

# 4. Backend
cd backend && uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# 5. Frontend (second terminal)
cd frontend && npm run dev

# 6. Tests
cd backend && pytest                       # integration and genai_live markers skipped by default
cd frontend && npx vitest run              # logic tests (ADR-24)

# 7. Offline prototype
#    After steps 1–3, disconnect the network, keep TRACE_LLM_ENABLED=false,
#    run steps 4 and 5, and follow scripts/offline_smoke.md.
```

No SAP credentials are needed. To reset local data, delete the file at `TRACE_DB_PATH`.

---

## 16. Implementation roadmap (P)

**M8 batches** (2026-10-31; one batch at a time, each with its tests):

| Batch | Scope | Gates |
|-------|-------|-------|
| 8A (built) | Typed `AnalyzerRunOutput` and `RunOutputs`; `transport_disruption/run.py::run_transport` over `TransportRunInputs`, composing the existing engine boundaries into one trace (the caller injects the trace builder and adds derivations, compliance, and the recommendation) | None. Extended in the M7 closeout: supply options (D1) and no candidates (D4) |
| 8B (built 2026-11-01) | `EffectiveInputs` and `ReferenceData` models (spec §7.6), `required_data` (P-18 TD default), the simulated adapter and `data/simulated/` (the TF-1 subset as data, not test code), mapping onto `TransportRunInputs` and compliance subjects; then `run(inputs, data)` | P-18 (TD default). Also: `shipment_quantity` and `packaging_profile` are required inputs when a route plan is given, "unknown" accepted (D3); the clarification loop and the analyzer schema must enforce it, and an "unknown" answer must reach the TTCE as a citable fact. **Built:** `models/reference.py`, `models/network.py`, `models/workspace.py`, `adapters/simulated.py`, `data/simulated/sim-network-v1/`, analyzer `required_data.py`, `inputs.py`, `run.py::run`; D3 in the schema (route-plan option) and intake ("unknown" kept as a fact); `candidate_options` added to the schema (spec §10.4). TF-1 V1 from facts and the dataset reproduces its golden values; insulin and AC-19 run through the same entry point (`tests/regression/test_dataset_run.py`). **Open:** declared excursions have no citable default (contracts §3.4) |
| 8C (built 2026-11-01) | `Workspace`, `Variant`, immutable baseline and variant input snapshots, `create_workspace`, `create_variant` (≤ 10), `reset_variant` | **P-31** (workspace ID), **P-33** (baseline edit error) |
| 8D (built 2026-11-01) | Control catalog (`controls.py`), `validate_edits` (contracts §8.5), `dependent_outputs` expansion (D-1) | P-32 (TD default) |
| 8E (built 2026-11-01) | `compute_changed_outputs` and `compare` (`ComparisonView`) | **Owner decision needed:** AC-29 lists "the ranking" and "the dossier" among `changed_outputs`, which are not `RunOutputs` positions, and does not say whether provenance-only differences (for example a rule result's reason text) count **Decided** (owner, 2026-11-01): value-only differences of catalogued positions (provenance, including reason texts, excluded); rank positions cover "the ranking"; `/dossier_version` is listed when the dossier changed |
| Run record (built 2026-11-01) | `Run` with its trace, dossier, and `dossier_version` | C-02 resolved (D5: a dossier in every run); persistence and execution are the M9 orchestrator (§5.2) |


This follows `CLAUDE.md` §12 without reordering. Each milestone's definition of done: its tests are written and pass, the import rules hold, nothing in `CLAUDE.md` §14 is ticked without passing tests, and the report states exactly what ran (`CLAUDE.md` §13).

**Cross-cutting C-10 gate: lifted (2026-10-31), D-E2 open.** Source assignment and claim provenance are decided (C-10, P-51). D-E2 is open but non-blocking: M2–M5 unknowns all read a data input (recorded finding), the M8 analyzer's paths are inspected when built, and `propagate_source` fails closed meanwhile. Contract-facing outputs of M2–M10 can now be built; they still have to be implemented and tested. No incomplete or placeholder Pydantic output models are permitted. C-08 was resolved on 2026-10-31 (`CLK-01` to `CLK-08`, `clock-v1`). D-E2 stays open.

| Milestone | `CLAUDE.md` step | Modules | Depends on | Tests | Acceptance focus | Owner decisions needed first |
|-----------|-----------------|---------|-----------|-------|------------------|------------------------------|
| **M1 Skeleton and contracts** | 1 | Repo files, `config.py`, `models/`, `pytest.ini`, `.env.example`, `.gitignore`, architecture tests | — | `contract/`, `architecture/` | AC-13 | P-08 (TD default acceptable). P-05, P-06, and P-07 are approved. |
| **M2 Stock-out Clock** | 2 | `engines/stockout/`, `traces/builder.py` (core) | M1 | `unit/engines/stockout`, `regression/test_insulin_clock.py`, `test_receipt_aware.py` | AC-01, AC-17, EC-CLK-01 to EC-CLK-16 | Contract-facing `InventoryImpact` and its CLK-01 to CLK-08 traces built in M7 batch 7B-2 (`trace.py`, `boundary.py`); D-E2 open, non-blocking. |
| **M3 TTCE** | 3 | `engines/ttce/`, the TF-1 subset of `data/simulated/`, `adapters/simulated.py` (loader) | M1 | `unit/engines/ttce`, `regression/test_tf1_*` (TTCE parts) | AC-26, AC-27, EC-TTC-* | P-23 (quote window); P-22 is a TD default. Contract-facing request, estimate, and cost-line models and TT/TC/TQ traces built in M7 batch 7B-4 (`models/ttce_request.py`, `models/transport.py`); the cost of a request without a shipment is blocked by D-E2. |
| **M4 Recovery Planner** | 4 | `recovery/` | M2, M3 | `unit/recovery`, insulin and TF-1 ranking regressions | AC-02, AC-28, EC-REC-* | P-26 and P-27 owner-approved; rule IDs per C-11 (resolved) and R-1 (`REC-RANK-07`). Contract-facing `PlannerResult` and `CandidateEvaluation` for transport candidates built in M7 batch 7B-5 (`models/recovery.py`); supply options wait on P-25 / C-05; no candidates is blocked by D-E2. |
| **M5 Compliance Engine** | 5 | `compliance/` + rule pack v2 | M1, M3 | `unit/compliance`, `regression/test_insulin_compliance.py` | AC-03, AC-30 to AC-33, EC-GDP-* | **P-25 / C-05, C-03, P-30** (C-09 approved 2026-10-31); Contract-facing `ComplianceResult` and GDP-* / CMP-AGG-01 traces for transport subjects built in M7 batch 7B-6 (`models/compliance.py`); supply-option subjects wait on P-25 / C-05. |
| **M6 Interpreter, Evidence, Router** | 6 | `interpreter/`, `evidence/`, `router/`, `analyzers/base.py`, analyzer `schema.py` + `coverage.py` | M1 | `unit/interpreter`, `unit/evidence`, `unit/router`, `analyzers/` | AC-21, AC-22, AC-24, EC-SEN-*, EC-EVD-*, EC-RTE-* | **P-11, P-15, P-34, P-37, P-38, P-39, P-46, P-47, P-48**; Contract-facing scenario, fact, clarification, routing, and coverage records still to build (C-10 decided; D-E2 open, non-blocking). P-13 and P-17 are TD defaults; P-50 is deferred outside the MVP. |
| **M7 Traces and Dossier** | 7 | `traces/`, `dossier/` | M2 to M5 | `unit/dossier`, `unit/traces` | AC-23, EC-DOS-*, EC-TRC-01 | C-01, C-02 (D5), C-08, C-11, P-25 / C-05 (D1, D2), P-40, P-51 resolved; C-10 decided, D-E2 open with its M7 exceptions resolved (D3, D4); `TraceEntry`, `MaterialClaim`, `Dossier`, `DossierRequest` (M7 form), `build_dossier`, `validate_dossier`, and `compute_dossier_version` built for transport alternatives and supply options; **M7 closeout (2026-11-01):** EC-DOS-04 cost note, `AuditEntry` and section 10 (D6, `with_audit_history`), insulin AC-02/AC-03/AC-23 and AC-19/EC-REC-01 through the contract path, AC-11, AC-15, AC-34, AC-43, EC-DOS-01, EC-DOS-02 cited (`regression/test_m7_acceptance.py`, `test_supply_contract.py`); an adapter (`profile_parameter`) supply option's dossier claims are blocked until the owner decides how they are cited; interpreter-derived facts are traced by `SEN-DER-01` at `/derived_inputs/<name>` (batch 7C) and claimed through that entry; claim IDs derived from section and key (owner decision 2026-10-31, an ADR-25 exception like T-1); section 10 entries come from the M9 audit log. EC-DOS-03 and the PENDING_APPROVAL part of AC-23 and AC-04 are M9. P-40 resolved (owner-directed). |
| **M8 Simulation Workspace** | 8 | `workspace/` (`variants.py`, `edits.py`, `changes.py`, `compare.py`, `runs.py`), analyzer `controls.py`, `inputs.py`, `required_data.py`, `run.py`, `adapters/simulated.py`, `data/simulated/` | M2 to M7 | `regression/test_workspace.py`, `test_dataset_run.py`, `analyzers/` | AC-29, AC-31, AC-32, AC-35 to AC-39, AC-41, AC-42 | **Complete (2026-11-01)** except the Should items (replay FR-WS-08 / AC-40 / EC-WS-05, FR-WS-16), which are deferred. Owner decisions (owner, 2026-11-01): P-31, P-32, P-33, P-18, ADR-10, AC-29 `changed_outputs` semantics, excursions required with a route plan, current-plan exclusion refused (422), workspace inputs (`excluded_profile_ids`, `rate_overrides`, `quotes`). Persistence, locking, audit, and ADR-23 are M9. |
| **M9 Orchestrator, persistence, audit, auth** | 9 | `orchestrator/` (incl. `persistence/`, `pipeline.py`, `codec.py`), `auth/`, `models/decision.py` | M1 to M8 | `tests/orchestrator/` | AC-04 to AC-09, AC-18, AC-23 (PENDING_APPROVAL part), AC-25, EC-DOS-03, EC-WS-07 | **Complete (2026-11-01).** Owner decisions approved: ADR-05/06/07 (SQLite, one transaction per use case, audit in the same database), ADR-08, ADR-22 / P-41, ADR-23, ADR-31 / P-36, ADR-32, P-44. P-43 and C-07 status codes are for M10; the HTTP API is M10. |
| **M10 API** | 10 | `api/` (`routes.py`, `errors.py`, `views.py`), `main.py`, `orchestrator/factory.py` | M9 | `tests/api/`, `tests/unit/test_main.py` | Spec §15.1 to §15.5 through HTTP: AC-04 to AC-09, AC-18, AC-25, FR-API-19, FR-API-20, FR-AUTH-03 to FR-AUTH-10, EC-AUTH-10 | **Complete (2026-11-01, Phase 4 steps 23, 24, 26, 27).** Every Must row of §7.2; rows 25 (Optional), 27, 28 (Should) not built. Owner decisions approved: ADR-15 (error body), ADR-16 / P-42 (404), ADR-17 (sync handlers), ADR-20 (no list endpoint), ADR-33 (`app/api/` routers), P-15, P-37 (422), P-43 (409 / 422 / 422), C-07 (422). Statuses live in one table, `models/errors.py::ERROR_STATUS`. Step 26: the affected shipment's dataset record becomes simulated adapter facts (FR-SEN-13). |
| **M11 Frontend** | 11 | `frontend/src/` | M10 | Vitest logic tests; `scripts/offline_smoke.md` | AC-12; FR-UI-01 to FR-UI-16 | **Complete (2026-11-01, Phase 5 steps 28 to 34 with Phase 4 step 25).** Owner decisions approved: ADR-12 (built-in React state), ADR-13 (view state, no router), ADR-14 (hand-written SVG chart), ADR-18 (Vite dev server), ADR-24 (Vitest for logic), ADR-34 (hand-written types). Sample scenarios are data in `frontend/public/examples/` (AC-20). |
| **M12 Should items** | 12 | `workspace/replay.py`, run list, comparison appendix | M10, M11 | AC-40, EC-WS-05 | FR-WS-08, FR-WS-16, FR-API-21, FR-UI-18 | — |
| **G1 SAP Generative AI Hub (gated)** | 13 | `llm/` real client, optional requirements file | M10; the `CLAUDE.md` §10.2 gate | Mocked tests; one manual verification record | FR-LLM-*, EC-LLM-* | Verification evidence; ADR-21 / P-45 for proposals and summaries |
| **G2 SAP HANA Cloud (gated)** | 14 | `adapters/hana.py`, optional requirements file | M9; the `CLAUDE.md` §10.3 gate | `integration`-marked tests | Read-only parity with the simulated adapter | Verification evidence; SAP source-precedence decision |

**Deferred and not scheduled:**
- run-history navigation (FR-WS-17, FR-UI-19);
- the `tariff_change`, `supplier_outage`, and `demand_shock` analyzers;
- live data;
- currency conversion;
- combined actions;
- FR-SEN-07 `name: value` parsing (Should; P-49); P-50 remains an owner decision only if that parser or optional FR-LLM-06 proposals are selected.

**Critical path for a working end-to-end prototype:** M1 → M11, with the owner decisions marked in bold. C-10 was decided on 2026-10-31 (D-E2 open, non-blocking); contract-facing outputs can now be built. G1 and G2 never block the prototype.

---

## 17. Requirement traceability (Q)

### 17.1 Architecture requirements

| Req | Requirement | Contract | TD section | Modules | Planned tests |
|-----|-------------|----------|-----------|---------|---------------|
| ARCH-01 | No scenario-specific logic in shared core | §0.3 | §5.4 | all core packages | `architecture/` fixture scan (AC-20) |
| ARCH-02 | Analyzers implement §6.4, versioned, registered, exposed | §3.3, §3.4 | §3.2, §4, §6 | `router/`, `analyzers/` | `GET /analyzers` test; registry tests |
| ARCH-03 | New analyzer without core edits | §3.4 | §3.2, §5.4 | `analyzers/base.py`, `router/registry.py` | AC-24 stub analyzer |
| ARCH-04 | Forms, controls, questions from schema and catalog | §2, §3.3 | §3.1, §10.2 | `interpreter/questions.py`, `analyzers/*/controls.py`, frontend `SchemaForm`/`ControlPanel` | Interpreter and control-catalog tests |
| ARCH-05 | Typed outputs with units, bases, supporting inputs, traces | §1.3, §1.6 | §5.1, §5.3 | `models/provenance.py` | `contract/` |
| ARCH-06 | Separate, versioned rule packs | §7 | §6.4 | `compliance/` | Rule-pack load and selection tests |
| ARCH-07 | Data via adapters called by the orchestrator | §0.3, §3.4 | §3.14, §5.4 | `adapters/`, `orchestrator/` | Import rules; adapter tests |
| ARCH-08 | Fixtures only as data and tests | — | §5.4 | `data/`, `tests/fixtures/` | AC-20 scan |
| ARCH-09 | Versions recorded on runs and dossiers | §1.4 | §6, §8.2 | `models/versions.py`, `runs.versions_json` | Run and dossier version tests |
| ARCH-10 | LLM isolated and validated | §11.8 | §3.15, §11 | `llm/` | EC-LLM-*, AC-10 |
| ARCH-11 | Engines reusable, no analyzer state | §4, §5 | §6.1, §6.2 | `engines/` | Import rules; engine purity tests |

### 17.2 Functional requirement groups

| Group | Contract | TD section | Modules | Tests |
|-------|----------|-----------|---------|-------|
| FR-SEN-01 to FR-SEN-16 | §2 | §3.1, §7.2 #4–#9 | `interpreter/`, `orchestrator/service.py` | EC-SEN-*, AC-22 |
| FR-EVD-01 to FR-EVD-08 | §9 | §3.3, §7.2 #7–#8 | `evidence/` | EC-EVD-*, AC-25, AC-49 |
| FR-RTE-01 to FR-RTE-09 | §3 | §3.2 | `router/` | EC-RTE-*, AC-21, AC-24 |
| FR-TRN-01 to FR-TRN-09 | §3.6 | §6 | `analyzers/transport_disruption/` | AC-04, AC-19, AC-26 to AC-38, AC-46 to AC-48 |
| FR-TTC-01 to FR-TTC-06 | §4 | §6.1 | `engines/ttce/` | EC-TTC-*, AC-26, AC-27 |
| FR-CLK-01 to FR-CLK-09 | §5 | §6.2 | `engines/stockout/` | EC-CLK-*, AC-01, AC-17 |
| FR-REC-01 to FR-REC-07 | §6 | §6.3 | `recovery/` | EC-REC-*, AC-02, AC-28 |
| FR-CMP-01 to FR-CMP-05, FR-GDP-01 to FR-GDP-07 | §7 | §6.4 | `compliance/` | EC-GDP-*, AC-03, AC-30 to AC-33 |
| FR-WS-01 to FR-WS-15 (FR-WS-08, FR-WS-16 Should; FR-WS-17 Deferred) | §8 | §3.4, §7.2 #12–#17 | `workspace/` | EC-WS-*, AC-29, AC-39, AC-41, AC-42 |
| FR-TRC-01 to FR-TRC-05 | §10.4 | §3.11, §13.4 | `traces/`, `WhyPanel` | EC-TRC-01, AC-43 |
| FR-DOS-01 to FR-DOS-10 (FR-DOS-09 Should) | §10 | §6.5 | `dossier/` | EC-DOS-*, AC-23 |
| FR-ORC-01 to FR-ORC-11 | §11 | §3.10, §8 | `orchestrator/` | EC-ORC-*, AC-04 to AC-09 |
| FR-AUD-01 to FR-AUD-06 | §11.7 | §3.12, §13.3 | `orchestrator/audit.py` | Audit tests |
| FR-LLM-01 to FR-LLM-09 | §11.8 | §3.15, §11 | `llm/` | EC-LLM-*, AC-10 |
| FR-API-01 to FR-API-21 | §11.6 | §7 | `api/` | `api/` tests, AC-11 |
| FR-UI-01 to FR-UI-17 (FR-UI-18 Should; FR-UI-19 Deferred) | — | §10 | `frontend/src/` | Vitest logic; smoke checklist; AC-12 |
| FR-AUTH-01 to FR-AUTH-10 | §11.6 guards | §9 | `auth/`, `api/deps.py` | EC-AUTH-*, AC-18 |
| NFR-01, NFR-02, NFR-04, NFR-08, NFR-18 | — | §5, §8, §14 | all | AC-15, AC-16, AC-44 |

---

## 18. Open decisions and source consistency (R)

**Classification key:**

- **Confirmed** = confirmed by source.
- **TD** = recommended and safe to decide in technical design.
- **Owner** = requires project-owner approval.
- **Deferred** = outside the MVP.
- **Approved** = decided by the project owner.

"Blocks" names the first milestone that cannot be completed without a decision. "—" means it does not block coding.

### 18.1 Source conflicts (contracts §14)

| ID | Topic | Class | Preferred resolution | Implementation impact | Blocks |
|----|-------|-------|----------------------|----------------------|--------|
| C-01 | Dossier hash scope vs. reproducibility | **Approved** (owner, 2026-10-31, architecture ADR-09B) | Hash sections 1–9 plus model and dataset versions; exclude run and variant IDs, timestamps, section 10, LLM narrative, and the version field itself. Canonical form per ADR-09A. Record the scope version in `dossiers.hash_scope_version`. Rationale: AC-15 determinism and AC-39 / EC-WS-10 reset reproducibility. | `dossier/canonical.py::hash_view` only | — (implementation waits on the `Dossier` model) |
| C-02 | Dossier on every run vs. decision-variant runs only | **Resolved** (D5, owner, 2026-11-01) | Every run (FR-WS-07 and FR-WS-14 need it) | `dossiers` row per run | M7 |
| C-03 | Partner qualification: dataset flag vs. rule-config list | Owner | Use the dataset `qualified` flag for transport alternatives; treat the rule-config list as the thresholds' version anchor. Needs a spec amendment. | `gdp_rules.partner_01` input | M5 |
| C-04 | FR-TTC-05 "HTTP 422" for a pure engine | Owner (low risk) | Validate at the workspace and intake boundary (ADR-19); the engine checks a precondition | `workspace/edits.py` | — |
| C-05 | Supply-option meanings without attribute names | **Resolved** (D1, D2, owner, 2026-11-01) | `SupplyOptionCompliance` (contracts §6.3) | `models/supply.py`, `compliance/boundary.py::supply_view`, `tests/fixtures/insulin_options.json` | M7 closeout (AC-03) |
| C-06 | `unknown` literal vs. `null` | **Approved** | P-05 `TracedValue` + `null_meaning` convention; recorded in spec §7.1 and `CLAUDE.md` §8.1 | All affected value models | — |
| C-07 | Non-compliant approval: 403 or 422 | **Approved** (owner, 2026-11-01) | 422 | `api/errors.py` | M10 |
| C-08 | Stock-out Clock lacks rule IDs | **Approved** (owner, 2026-10-31) | `CLK-01` projection and horizon roll-forward, `CLK-02` days of cover, `CLK-03` breach day, `CLK-04` stock-out day, `CLK-05` last fully covered day, `CLK-06` uncovered days, total unmet, minimum inventory, `CLK-07` `S(d)` quantity, needed-by, prevents, `CLK-08` `K(d)` quantity, needed-by, maintains; rule version `clock-v1` (spec §8.3). This supersedes the earlier ten-ID proposal. | `engines/stockout/rules.py` | — |
| C-09 | `rule_set_version` vs. pack version | **Approved** (owner, 2026-10-31) | Pack version (`v2`) identifies rules; `rule_set_version` identifies the threshold config file version; both recorded. GDP-* trace entries carry `rule_pack_version`, with thresholds as `config` inputs identified by `rule_set_version` | `VersionSet`, audit, traces | — |
| C-10 | `source` for TRACE-computed records | **Approved except D-E2** (owner, 2026-10-31) | Direct vs. propagated source; complete data dependencies; configuration excluded; `trace_workflow` for workflow-only records (AC-11 amended); decision record and pure state-transition audit entries `trace_workflow`. D-E2 open: M2–M5 finding recorded (`tests/regression/test_unknown_inputs.py`); revisit in M8; `propagate_source` fails closed; non-blocking for M7. SAP precedence separate. | `models/provenance.py::propagate_source`, `orchestrator/provenance.py` | — |
| C-11 | Ranking and selection rule IDs missing (FR-TRC-01, FR-TRC-02, AC-43) | **Approved** (owner, 2026-10-31) | `REC-RANK-01` to `REC-RANK-06` (FR-REC-04 keys in order) and `REC-SELECT-01` (highest-ranked compliant candidate, or `null`); rule version `recovery-planner-v1`, recorded as the required `VersionSet.recovery_planner_version` (spec §10.7) | `recovery/rules.py`, `models/versions.py` | — |

### 18.2 Pending Specification items (contracts §13)

| ID | Topic | Class | Preferred resolution | Blocks |
|----|-------|-------|----------------------|--------|
| P-01 | Leg mode | TD | Single-mode legs | — |
| P-02 | Season and weather codes | TD | Validate against dataset values | — |
| P-03 | Capacity % | TD | 0–100 | — |
| P-04 | Currency validation | TD | Three-letter uppercase pattern | — |
| P-05 | Unknown / null envelope | **Approved** | Contracts §1.3 as written | — |
| P-06 | Unit vocabulary | **Approved** (owner, confirmed 2026-10-31) | Contracts' fixed set; `day` only, never `days` | — |
| P-07 | Output paths | **Approved** (owner, 2026-10-31) | RFC 6901 JSON Pointer (`models/common.py::JsonPointer`, `json_pointer`, `parse_json_pointer`). Follow-up for M8: key `RunOutputs` collections by candidate ID so pointers stay stable when the candidate set changes. | — |
| P-08 | Version strings | TD; clock value **Approved** (2026-10-31) | `clock-v1` (approved); `transport_disruption-v1` and dataset from manifest remain TD defaults | — |
| P-09 | Unmapped facts | TD | `mapping_status` | — |
| P-10 | Keyword table | TD | JSON `{version, entries: [{phrase, type, subtype}]}` | — |
| P-11 | Evidence on intake facts | Owner | Allow `evidence_ids`; no assumptions at intake | M6 |
| P-12 | `dataset_ref` | TD | Contracts' recommendation | — |
| P-13 | Multiple keyword matches | TD | Return all; user confirms | — |
| P-14 | Question templates | TD | One per input type plus conflict, type, analyzer choice | — |
| P-15 | Unknown `question_id` | **Approved** (owner, 2026-11-01) | 422 | M6 |
| P-16 | Schema type vocabulary | TD | §1.2 primitives | — |
| P-17 | "One of" inputs | TD | `required_group` | — |
| P-18 | `required_data` | **Approved** (owner, 2026-11-01) | Entity type + IDs (`None`: all of the type) | M8 batch 8B |
| P-19 | Leg references | TD | 1-based index | — |
| P-20 | Quote link | TD | `profile_id` | — |
| P-21 | Output ordering | **Approved** (owner, 2026-10-31, as PO-1) | Ascending ID, code-point order; presentation order defined explicitly (contracts §8.3) | — |
| P-22 | Partial timelines | TD | Known legs, then stop with reason | — |
| P-23 | Quote window | Owner | Inclusive both ends | M3 (AC-37) |
| P-24 | Zero receipts | TD | Allowed (consistent with "non-negative", FR-CLK-02) | — |
| P-25 | Supply-option compliance attributes | **Resolved** (D1, D2, owner, 2026-11-01) | `SupplyOptionCompliance` (contracts §6.3) | M7 closeout (AC-03) |
| P-26 | Candidate IDs | **Approved** (owner, 2026-10-31) | `profile_id` / `option_id`; unique across both (CID-1, `CANDIDATE_ID_CONFLICT`) | — |
| P-27 | ID collation | **Approved** (owner, 2026-10-31) | Unicode code point; never insertion order or locale collation | — |
| P-28 | Rule-pack file | TD | JSON | — |
| P-29 | Rule reason codes | TD | Small per-rule code + text; `insufficient_data` unchanged | — |
| P-30 | Applicable rules | Owner | All nine for `gdp_cold_chain` | M5 |
| P-31 | Workspace ID | **Approved** (owner, 2026-11-01) | Equal to scenario ID | M8 |
| P-32 | Edit addressing | **Approved** (owner, 2026-11-01) | Input names | M8 |
| P-33 | Baseline edit | **Approved** (owner, 2026-11-01) | 409 `VARIANT_LOCKED` | M8 |
| P-34 | Web source | Owner | Locator is an `http(s)` URL | M6 |
| P-35 | Excerpt length | TD | Config value (e.g., 500 characters) | — |
| P-36 | Verification storage | **Approved** (owner, 2026-11-01) | Separate verification events | M9 |
| P-37 | Verify simulated evidence | **Approved** (owner, 2026-11-01) | 422 | M6 |
| P-38 | Simulated-only evidence basis | Owner | `simulated` | M6 |
| P-39 | Superseded evidence | Owner | Only current records count | M6 |
| P-40 | Claim kinds | **Approved** (owner-directed, 2026-10-31) | `ClaimKind` = exactly the spec §7.7 list | — |
| P-41 | Stuck pre-approval decisions | **Approved** (owner, 2026-11-01) | Allow `WITHDRAWN` from `DETECTED` to `COMPLIANCE_CHECKED`; needs a spec §7.8 amendment | M9 |
| P-42 | Unknown IDs | **Approved** (owner, 2026-11-01) | 404 | M10 |
| P-43 | Three status codes | **Approved** (owner, 2026-11-01) | 409 / 422 / 422 | M10 |
| P-44 | Audit actions | **Approved** (owner, 2026-11-01) | §13.3 vocabulary | — |
| P-45 | LLM proposal and summary triggers | Deferred | Define with G1 | G1 |
| P-46 | `scenario_id` format | Owner | e.g., 1–64 characters `[A-Za-z0-9._-]` | M6 |
| P-47 | Server fields in `EvidenceInput` | Owner | Reject (422), consistent with `extra="forbid"` | M6 |
| P-48 | Clients submitting `simulated_fixture` | Owner | Not allowed | M6 |
| P-49 | `name: value` matching | Deferred | Decide only if FR-SEN-07 is built | — |
| P-50 | Basis of proposed facts | Deferred for MVP; owner decision if feature selected | Needed only before FR-SEN-07 or optional FR-LLM-06 fact proposals are implemented | G1 / optional Should feature only |
| P-51 | Claim vs. value provenance | **Approved** (owner, 2026-10-31) | One atomic assertion per claim; with a value, equal `basis`, `source`, and `supporting_inputs`; complete transitive references, sorted by code point (contracts §10.4) | — |

### 18.3 Architecture decisions (architecture §15)

| ADR | Topic | Source status | Class here | Preferred / note | Blocks |
|-----|-------|---------------|-----------|------------------|--------|
| ADR-01 | Modular monolith | Confirmed | Confirmed | — | — |
| ADR-02 | Stack | Confirmed | Confirmed | — | — |
| ADR-03 | Functional core | Confirmed | Confirmed | — | — |
| ADR-04 | Analyzer composes engines | Recommended | TD | Adopted (§6) | — |
| ADR-05 | Persistence technology | **Approved** (owner, 2026-11-01) | Owner | SQLite stdlib (§8) | M9 |
| ADR-06 | Transactions | **Approved** (owner, 2026-11-01) | Owner | §8.4 | M9 |
| ADR-07 | Audit storage | **Approved** (owner, 2026-11-01) | Owner | Same database | M9 |
| ADR-08 | Single worker + locks | **Approved** (owner, 2026-11-01) | TD | Adopted (§8.5) | — |
| ADR-09 | Canonical JSON and hash scope | **Confirmed by the owner** (ADR-09A, ADR-09B) | Approved | = C-01 | — |
| ADR-10 | JSON config and data | **Approved** (owner, 2026-11-01) | TD | Adopted: `sim-network-v1` manifest and entity files | M8 batch 8B |
| ADR-11 | Workspace ID | **Confirmed** (owner, 2026-11-01) | Owner | = P-31 | M8 |
| ADR-12 | Frontend state | **Approved** (owner, 2026-11-01) | Owner | Built-in React state | M11 |
| ADR-13 | Navigation | **Approved** (owner, 2026-11-01) | Owner | View state | M11 |
| ADR-14 | Chart | **Approved** (owner, 2026-11-01) | Owner | SVG | M11 |
| ADR-15 | Error body and codes | **Approved** (owner, 2026-11-01) | Owner | §13.1, §13.2 | M10 |
| ADR-16 | Unknown IDs | **Approved** (owner, 2026-11-01) | Owner | 404 | M10 |
| ADR-17 | Sync handlers | **Approved** (owner, 2026-11-01) | TD | Adopted | — |
| ADR-18 | Serving frontend | **Approved** (owner, 2026-11-01) | Owner | Vite dev server for the demo | M11 |
| ADR-19 | FR-TTC-05 placement | Recommended | Owner (low risk) | = C-04 | — |
| ADR-20 | List endpoint gap | **Approved** (owner, 2026-11-01) | Owner | No list endpoint in the MVP; the UI keeps session IDs | — |
| ADR-21 | LLM triggers | Pending Confirmation (gap) | Deferred | = P-45 | G1 |
| ADR-22 | Pre-approval exit | **Approved** (owner, 2026-11-01) | Owner | = P-41 | M9 |
| ADR-23 | Evidence and non-decision variants | **Approved** (owner, 2026-11-01) | Owner | Recalculate on the next edit only | M8 |
| ADR-24 | Frontend tests | **Approved** (owner, 2026-11-01) | Owner | Vitest for logic tests (one dev dependency) | M11 |
| ADR-25 | ID generation | Recommended | TD | Injected generator (`uuid4` in production); exceptions: trace IDs (T-1) and claim IDs (owner decisions 2026-10-31), derived from content so the dossier hash is reproducible | — |
| ADR-26 | Runs with dossiers | Pending Confirmation (source inconsistency) | Owner | = C-02 | M7 |
| ADR-27 | Import rules | Recommended | TD | Adopted (§5.4) | — |
| ADR-28 | Explicit registry | Recommended | TD | Adopted | — |
| ADR-29 | Analyzer conflict checks | Recommended | TD | Adopted | — |
| ADR-30 | Append-only facts | Recommended | TD | Adopted (§8.2) | — |
| ADR-31 | Verification storage | **Approved** (owner, 2026-11-01) | Owner | = P-36 | M9 |
| ADR-32 | Decision-variant permission | **Approved** (owner, 2026-11-01) | Owner | Any role, audited | M9 |
| ADR-33 | Route layout | **Approved** (owner, 2026-11-01) | Owner | `app/api/` routers | M10 |
| ADR-34 | Frontend types | **Approved** (owner, 2026-11-01) | Owner | Hand-written TypeScript types | M11 |
| ADR-35 | Env variable names | Pending Confirmation | Owner | §12.1 `TRACE_`-prefixed names | M1 |

### 18.4 Owner decision checklist, in milestone order

1. **Before M1 is finished:** ADR-35 (environment-variable names). P-05 / C-06 are approved and recorded in spec §7.1 and `CLAUDE.md` §8.1; P-06 and P-07 are approved; P-08 has a TD default.
2. **Before M2 contract-facing outputs are finalized:** C-10 (approved 2026-10-31; D-E2 open, revisit in M8).
3. **Before M3 is finished:** P-23.
4. **Before M5 is finished:** P-25 / C-05, C-03, P-30 (C-09 approved 2026-10-31).
5. **Before M6 is finished:** P-11, P-15, P-34, P-37, P-38, P-39, P-46, P-47, P-48.
6. **Before M7 is finished:** C-02 / ADR-26. (C-01 / ADR-09, C-08, C-11, P-40, and P-51 approved 2026-10-31; C-10 approved except D-E2, which is non-blocking.)
7. **Before M8 is finished:** ADR-11 / P-31, P-33, ADR-23.
8. **Before M9 is finished:** ADR-05/06/07, ADR-22 / P-41, ADR-31 / P-36, ADR-32.
9. **Before M10 is finished:** ADR-15, ADR-16 / P-42, P-43, C-07, ADR-33.
10. **Before M11 is finished:** ADR-12, ADR-13, ADR-14, ADR-18, ADR-24, ADR-34 (frontend implementation decisions; approved 2026-11-01).

Items C-03, C-05, and P-41 need amendments to `CLAUDE.md` or the spec before the contracts can be finalized.

---

## 19. Consistency review

| Check | Result |
|-------|--------|
| Source documents modified | None |
| Calculations, golden values, ranking keys, GDP rules, state transitions | Referenced, not changed (§6, §8.4) |
| Component boundaries | Orchestrator-only persistence and adapters; pure engines; analyzer composition only inside `run`; compliance and dossier called by the orchestrator (§3, §5) |
| Contracts reused | All contract sections mapped (§4); no model redefined |
| Pending and conflicts | All P-01 to P-51, C-01 to C-11, and ADR-01 to ADR-35 classified (§18); P-05 / C-06, C-01, C-08, C-11, P-27, P-40, and P-51 approved by the owner; C-10 approved except D-E2 (open, revisit in M8); SAP source precedence open |
| SAP | No SAP dependency in the default build; access statuses from source documents only; G1 and G2 gated (§11, §16) |
| Implementation status | Nothing implemented; no test executed |
