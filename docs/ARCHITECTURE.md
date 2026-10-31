# TRACE System Architecture

| Field | Value |
|-------|-------|
| Document | System architecture (Development Step 7) |
| Status | Draft for review. **No application code exists yet.** Nothing described here is implemented. |
| Inputs | `CLAUDE.md` and `docs/PRODUCT_SPEC.md` (referred to below as "spec"), read in full |
| Authority | `CLAUDE.md` is authoritative for engineering rules, calculation conventions, ranking rules, and golden values. The spec is authoritative for product requirements, functional behavior, data models, API capabilities, and acceptance criteria. This document must agree with both. Where it seems not to, the source documents win and this document must be corrected. |
| Scope | How TRACE is structured and how its parts interact. It does not change any requirement, formula, ranking rule, golden value, or acceptance criterion. |

## How to read this document

Every architectural statement carries one of three statuses:

| Status | Meaning |
|--------|---------|
| **Confirmed** | Stated in, or directly required by, `CLAUDE.md` or the spec. The source is cited. |
| **Recommended** | An implementation choice the source documents leave open, proposed here with reasoning. It is not yet approved. |
| **Pending Confirmation** | An open decision, or an inconsistency between the source documents, that needs the project owner's decision before or during implementation. |

All decisions are collected in the Architecture Decision Register (§15). Names of Python functions, classes, and modules below are **illustrative**. The spec says interface names may change during implementation (spec §6.4). Endpoint paths come from spec §10.15 and §10.17 unless marked otherwise.

---

## 1. Architecture overview

### 1.1 Architectural style

TRACE is a **modular monolith** with a **functional core and an imperative shell**:

- **One backend process** (FastAPI) and **one single-page frontend** (React + TypeScript, built with Vite). There are no microservices, queues, cloud services, or external databases (Confirmed: `CLAUDE.md` §1 rule 8, §11).
- **Functional core:** every quantitative and decision-relevant computation is a pure, deterministic function. This covers type suggestion, routing, transit and cost estimation, inventory projection, candidate evaluation and ranking, compliance evaluation, dossier generation and validation, and state-transition validation (Confirmed: `CLAUDE.md` §1 rule 1; spec NFR-01, NFR-02).
- **Imperative shell:** the **Decision Orchestrator** is the only component that persists data or calls adapters (Confirmed: spec FR-ORC-11, ARCH-07). It loads data, invokes pure components with that data as arguments, persists the results, writes audit entries, and enforces the state machine and approval rules.
- **Ports and adapters at the edges:** data access goes through adapter interfaces. The simulated data adapter is the default (Confirmed: ARCH-07). The optional LLM client and the deferred SAP HANA Cloud adapter sit behind the same kind of boundary.

### 1.2 Layers

| Layer | Contents | May depend on |
|-------|----------|---------------|
| **Presentation** | React + TypeScript single-page application | Backend HTTP API only |
| **API** | FastAPI route handlers, request/response models, authentication and authorization dependencies, error mapping | Application layer, domain models |
| **Application** | Decision Orchestrator: use-case methods, state machine enforcement, transactions, audit writing, recalculation pipeline coordination | Domain components, engines, domain models, infrastructure interfaces |
| **Domain components** | Scenario Interpreter, Evidence Manager, Analyzer Router, Simulation Workspace logic, analyzers, Recovery Planner, Compliance Engine, Dossier Builder and Validator, calculation-trace builders | Engines, domain models (never infrastructure) |
| **Engines** | TTCE, Stock-out Clock (reusable, pure libraries) | Domain models only |
| **Domain models** | Pydantic contracts: `basis`, `source`, `supporting_inputs`, units, scenario, fact, evidence, variant, run, estimates, dossier, decision, audit entry | Nothing else in TRACE |
| **Infrastructure** | Persistence repository, append-only audit store, Simulated Data Adapter, demo session store, configuration loader, optional LLM client, deferred HANA adapter | Domain models; called only by the application layer |

### 1.3 Frontend and backend separation

- The frontend is a client of the HTTP API. It holds **no calculation, compliance, ranking, or approval authority**. Every number it shows comes from a backend response with its basis and trace reference (Confirmed: FR-UI-11 "The backend enforces all of this independently", FR-TRC-05).
- Communication is JSON over HTTP with a Bearer token from demo authentication (Confirmed: FR-AUTH-05).
- The frontend may disable controls for a better user experience, but the backend independently validates every request (Confirmed: FR-UI-11, FR-WS-11).

### 1.4 Isolating deterministic logic from API handling

Route handlers do three things only:

1. validate and parse the request with Pydantic;
2. resolve the session (authentication) and check the role where required;
3. call one Decision Orchestrator method and map its result or error to an HTTP response.

Route handlers contain no business logic (Confirmed: NFR-13 "Business logic lives in pure functions separate from FastAPI routes"). Pure components receive timestamps and IDs as arguments, so they can be tested without FastAPI, a database, or a clock (Confirmed: NFR-02).

### 1.5 How the Decision Orchestrator coordinates the system

The orchestrator is the application service layer. For each use case it:

1. loads the current records from persistence;
2. loads any reference data needed through the Simulated Data Adapter;
3. calls the relevant pure components in the order in spec §6.1;
4. validates every component output at the boundary (typed Pydantic contracts);
5. checks the state transition against the state machine (spec §7.8);
6. persists new or changed records and the audit entries **in one transaction** (Recommended, §8.4);
7. returns a typed result to the API layer.

Components never call each other as agents. Collaboration happens only through the orchestrator (Confirmed: spec §6.2, `CLAUDE.md` §2.1). One clarification applies inside an analyzer: an analyzer's `run` composes the reusable engines (TTCE, Stock-out Clock) and the Recovery Planner as **pure library calls**. These are function calls inside one pure computation, not agent-to-agent messages (Recommended, ADR-04).

### 1.6 Supporting future analyzers

- Analyzers implement the ScenarioAnalyzer contract (spec §6.4) and are registered in an analyzer registry (Confirmed: ARCH-02).
- Shared core modules hold no logic specific to a scenario type, product, event, network element, or fixture (Confirmed: ARCH-01, ARCH-08).
- Intake forms, workspace controls, missing-input detection, and clarification questions are generated from each analyzer's input schema and control catalog (Confirmed: ARCH-04).
- Adding an analyzer requires only its module, its registration, its rule packs (if any), its control catalog, and its tests (Confirmed: ARCH-03). This is verified by a test-only stub analyzer that is excluded from the production registry (AC-24).

### 1.7 Why this style suits the TRACE MVP

| Need | How the style meets it |
|------|------------------------|
| Hackathon delivery, one small team | One deployable backend and one frontend; no distributed-systems overhead. |
| Golden values and byte-identical determinism (AC-15) | Pure functions with injected time and IDs; full recalculation per run with no caching (spec §6.6). |
| Fail-closed safety (NFR-04) | One process, one transaction boundary per use case, and one place (the orchestrator) that commits state, runs, and audit entries together. |
| Interactive recalculation within 500 ms (NFR-18) | In-process function calls over small datasets; no network hops between components. |
| Extensibility (NFR-15) | Plugin-style analyzer registry over shared, scenario-agnostic core modules. |
| Offline operation (NFR-08) | All MVP dependencies are local; optional and deferred integrations are behind disabled adapters. |

---

## 2. System context

```mermaid
flowchart LR
    planner(["Planner"])
    approver(["Approver"])

    subgraph local["Local machine: MVP runs fully offline"]
        fe["TRACE frontend<br/>React + TypeScript, Vite"]
        be["TRACE backend<br/>FastAPI, Python 3.11+"]
        ds[("Simulated network dataset<br/>sim-network-v1 and simulated master data")]
        store[("Local persistence<br/>technology pending, ADR-05")]
    end

    genai["SAP Generative AI Hub<br/>OPTIONAL: disabled by default,<br/>application access not verified"]
    hana["SAP HANA Cloud<br/>DEFERRED: access not verified"]
    live["Live transport, weather, pricing,<br/>and disruption data<br/>DEFERRED: not integrated"]

    planner -->|uses browser| fe
    approver -->|uses browser| fe
    fe -->|JSON over HTTP with Bearer token| be
    be -->|reads via Simulated Data Adapter| ds
    be -->|orchestrator persists| store
    be -.->|only after verification and TRACE_LLM_ENABLED=true| genai
    be -.->|future adapter, not built| hana
    be -.->|not in MVP| live
```

| Element | MVP status | Source |
|---------|------------|--------|
| Planner, Approver | Human roles. Both use the same frontend; roles come from demo authentication. | FR-AUTH-02 |
| TRACE frontend, TRACE backend | MVP build targets. **Not yet implemented.** | `CLAUDE.md` §11, §14 |
| Simulated network dataset | MVP dependency, read-only, labelled simulated | Spec §4.1, §7.6 |
| Local persistence | MVP dependency; technology pending | §8 below |
| SAP Generative AI Hub | Optional. Disabled by default. Application-level access **not verified**. | Spec §4.2; `CLAUDE.md` §10 |
| SAP HANA Cloud | Deferred. Access **not verified**. No adapter exists. | Spec §4.3; `CLAUDE.md` §10.3 |
| Live transport, weather, pricing, disruption data | Deferred. **Not integrated.** | Spec §9.8 |

Solid arrows are MVP dependencies. Dotted arrows are optional or deferred and must be inactive in the default configuration (Confirmed: NFR-08).

---

## 3. Container and component architecture

### 3.1 Containers

```mermaid
flowchart TB
    subgraph browser["Browser"]
        spa["React + TypeScript SPA<br/>screens, API client, in-memory session token"]
    end

    subgraph backend["Backend process: single FastAPI application"]
        api["API layer<br/>routes, Pydantic request and response models,<br/>auth dependencies, error mapping"]
        orch["Decision Orchestrator<br/>application service layer"]
        domain["Domain components and engines<br/>pure, deterministic"]
        infra["Infrastructure<br/>persistence repository, audit store,<br/>Simulated Data Adapter, session store,<br/>config, optional LLM client"]
    end

    files[("Simulated dataset and versioned config files<br/>network, rule packs, keyword table")]
    db[("Local persistence<br/>pending ADR-05")]

    spa -->|HTTP JSON| api
    api --> orch
    orch --> domain
    orch --> infra
    infra --> files
    infra --> db
```

### 3.2 Backend components

The diagram is split into logical views to stay readable. Arrows mean "calls" or "depends on".

**View A: orchestration and core components**

```mermaid
flowchart LR
    api["FastAPI API layer"]
    auth["Demo Authentication<br/>session store"]
    orch["Decision Orchestrator"]

    subgraph core["Core components: pure"]
        interp["Scenario Interpreter<br/>formerly Disruption Sentinel"]
        evid["Evidence Manager"]
        router["Analyzer Router<br/>+ analyzer registry"]
        ws["Simulation Workspace logic"]
        analyzer["transport_disruption analyzer"]
        comp["Compliance Engine"]
        dossier["Dossier Builder and Validator"]
    end

    subgraph support["Supporting infrastructure"]
        repo["Persistence repository<br/>incl. Calculation Trace Store"]
        audit["Audit Log<br/>append-only"]
        sim["Simulated Data Adapter"]
        llm["Optional LLM client<br/>+ deterministic validators"]
    end

    api --> auth
    api --> orch
    orch --> interp
    orch --> evid
    orch --> router
    orch --> ws
    orch --> analyzer
    orch --> comp
    orch --> dossier
    orch --> repo
    orch --> audit
    orch --> sim
    orch -.->|optional, outside the run pipeline| llm
    router --> analyzer
```

**View B: inside an analyzer run (pure computation)**

```mermaid
flowchart LR
    run["analyzer.run(inputs, data)"]
    ttce["TTCE<br/>transit time, arrival, cost"]
    clock["Stock-out Clock<br/>inventory impact"]
    planner["Recovery Planner<br/>candidates, evaluation, ranking"]
    traces["Trace builders"]
    models["Pydantic domain models"]

    run --> ttce
    run --> clock
    run --> planner
    planner --> clock
    run --> traces
    ttce --> models
    clock --> models
    planner --> models
```

The orchestrator then passes the analyzer's typed outputs to the Compliance Engine and the Dossier Builder (View A). It never lets the analyzer call them directly.

**Supporting components**

| Component | Role |
|-----------|------|
| Pydantic domain models | Shared typed contracts used at every boundary (Confirmed: spec §6.2 contract rules, NFR-13). |
| Simulated Data Adapter | Read-only access to `sim-network-v1` and simulated master data. The default adapter (Confirmed: ARCH-07). |
| Calculation Trace Store | Traces are built by pure trace builders during a run and persisted inside the immutable run record by the orchestrator (Confirmed: FR-TRC-01; storage placement Recommended, §8). |
| Audit Log | Append-only store written only by the orchestrator, in the same transaction as the change it records (Confirmed: FR-AUD-03, FR-AUD-04; mechanism Recommended, §8.4). |
| Demo Authentication | In-memory session store, login and logout, role checks (Confirmed: FR-AUTH-01 to FR-AUTH-10). |
| Optional LLM integration and validators | Disabled by default. Called only by the orchestrator, outside the run pipeline. Every output passes deterministic validators (Confirmed: FR-LLM-01 to FR-LLM-09). |
| FastAPI API layer | Request validation, authentication, error mapping, and orchestrator calls (Confirmed: NFR-13). |

### 3.3 Frontend components and communication

```mermaid
flowchart TB
    subgraph spa["React SPA"]
        session["Session context<br/>token in memory only"]
        client["API client<br/>fetch + Bearer header"]
        login["Login screen"]
        intake["Scenario intake"]
        clarify["Clarification panel"]
        coverage["Coverage report view"]
        evidence["Evidence panel"]
        workspace["Simulation workspace<br/>PRIMARY SCREEN"]
        dossierv["Dossier view + approval"]
        auditv["Audit trail view"]
    end
    backend["FastAPI backend"]

    login --> session
    intake --> client
    clarify --> client
    coverage --> client
    evidence --> client
    workspace --> client
    dossierv --> client
    auditv --> client
    session --> client
    client -->|HTTP JSON| backend
```

The workspace's internal structure is described in §10.

---

## 4. End-to-end system workflow

### 4.1 Main pipeline and alternative paths

```mermaid
flowchart TD
    A["Raw scenario input<br/>POST /scenarios"] --> V{"Request valid?"}
    V -->|no| E422["HTTP 422 naming the field;<br/>rejected input audited"]
    V -->|yes| I["Scenario Interpreter<br/>facts with basis, type suggestion,<br/>missing inputs, conflicts"]
    I --> T{"Type declared or confirmed?"}
    T -->|no| NC["NEEDS_CLARIFICATION<br/>questions incl. type confirmation"]
    NC -->|answers via POST clarifications| I
    T -->|yes| R["Analyzer Router<br/>assess_coverage on every analyzer"]
    R -->|needs_input or multiple supported| NC
    R -->|none applicable| CU["COVERAGE_UNAVAILABLE<br/>coverage report, no recommendation"]
    CU -->|new input or reclassification| I
    R -->|exactly one supported| D["DETECTED<br/>workspace + baseline variant created"]
    D --> RUN["Run: Simulation Workspace pipeline<br/>TTCE, Stock-out Clock, Recovery Planner,<br/>Compliance Engine, Dossier Builder and Validator"]
    RUN --> DV{"Run valid?<br/>traces complete, dossier valid"}
    DV -->|no| FAIL["Fail closed: run not committed,<br/>state not advanced, failure audited"]
    DV -->|yes| P["PENDING_APPROVAL<br/>current dossier + dossier_version"]
    P --> RC{"Any compliant candidate?"}
    RC -->|no| NOREC["recommended = null;<br/>approval unavailable;<br/>approver may reject with reason"]
    RC -->|yes| H["Human approval<br/>approver + current dossier_version"]
    H -->|approve| AP["APPROVED<br/>decision variant locked"]
    H -->|reject with reason| RJ["REJECTED"]
    NOREC -->|reject with reason| RJ
    AP -->|explicit execute| EX["EXECUTED_SIMULATED<br/>no external system called"]
    NC -->|withdraw with reason| W["WITHDRAWN"]
    CU -->|withdraw with reason| W
```

| Alternative path | Behavior | Source |
|------------------|----------|--------|
| `NEEDS_CLARIFICATION` | Missing required inputs, unconfirmed proposals, unaccepted bases, conflicts, unconfirmed type, or several supported analyzers. No runs, candidates, or recommendations exist. | Spec §6.5, FR-SEN-08 to FR-SEN-10, FR-ORC-10 |
| `COVERAGE_UNAVAILABLE` | Confirmed type has no analyzer, the type is `other`, or no analyzer applies. Produces a coverage report, never a recommendation. | FR-RTE-04, FR-RTE-08 |
| No compliant candidate | `recommended = null`. Approve is unavailable. The decision can still be rejected with a reason. | FR-ORC-03, EC-REC-02 |
| Invalid input | HTTP 422 naming the field. For workspace edits, the variant and its current run are unchanged. | FR-SEN-01, FR-SEN-03, FR-WS-05 |
| Failed dossier validation | Blocks `PENDING_APPROVAL`, or rejects the edit and rolls back the variant. Audited. | FR-DOS-02, FR-WS-14 |

### 4.2 Decision state machine

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> NEEDS_CLARIFICATION
    NEEDS_CLARIFICATION --> RECEIVED
    RECEIVED --> COVERAGE_UNAVAILABLE
    COVERAGE_UNAVAILABLE --> RECEIVED
    RECEIVED --> DETECTED
    DETECTED --> ASSESSED
    ASSESSED --> OPTIONS_GENERATED
    OPTIONS_GENERATED --> COMPLIANCE_CHECKED
    COMPLIANCE_CHECKED --> PENDING_APPROVAL
    PENDING_APPROVAL --> APPROVED
    PENDING_APPROVAL --> REJECTED
    APPROVED --> EXECUTED_SIMULATED
    RECEIVED --> WITHDRAWN
    NEEDS_CLARIFICATION --> WITHDRAWN
    COVERAGE_UNAVAILABLE --> WITHDRAWN
    REJECTED --> [*]
    EXECUTED_SIMULATED --> [*]
    WITHDRAWN --> [*]
```

These are exactly the transitions in spec §7.8 (Confirmed). The orchestrator holds the transition table as data and rejects, without side effects, any transition not in it, auditing the attempt (FR-ORC-02). Later runs of the decision variant in `PENDING_APPROVAL` update the current dossier and `dossier_version` without changing state.

Gap: the source documents define no exit from `DETECTED` to `COMPLIANCE_CHECKED` if a valid run never succeeds. See ADR-22.

### 4.3 Sequence: scenario submission and assessment

```mermaid
sequenceDiagram
    actor Planner
    participant FE as Frontend
    participant API as FastAPI route
    participant AUTH as Demo auth
    participant ORC as Decision Orchestrator
    participant INT as Scenario Interpreter
    participant RTR as Analyzer Router
    participant AN as transport_disruption analyzer
    participant CMP as Compliance Engine
    participant DOS as Dossier Builder and Validator
    participant SIM as Simulated Data Adapter
    participant DB as Persistence and Audit

    Planner->>FE: Enter description and/or structured facts
    FE->>API: POST /scenarios with Bearer token
    API->>AUTH: Resolve session (any role)
    AUTH-->>API: user_id, role
    API->>ORC: submit_scenario(input, actor, now)
    ORC->>DB: Idempotency and open-decision checks (FR-SEN-14, FR-SEN-15)
    ORC->>INT: interpret(input, registry schemas, keyword table)
    INT-->>ORC: Scenario with facts, type status, gaps, questions
    alt type not declared or confirmed, or inputs missing
        ORC->>DB: Persist scenario as NEEDS_CLARIFICATION + audit (one transaction)
        ORC-->>API: Scenario with questions
    else type confirmed
        ORC->>RTR: route(scenario)
        RTR->>AN: assess_coverage(scenario)
        AN-->>RTR: supported, needs_input, or not_applicable
        alt no analyzer applies
            RTR-->>ORC: Coverage report
            ORC->>DB: Persist COVERAGE_UNAVAILABLE + audit
            ORC-->>API: Coverage report
        else exactly one supported
            RTR-->>ORC: Routing decision with analyzer id and version
            ORC->>SIM: Load required_data(scenario)
            SIM-->>ORC: Simulated reference data
            ORC->>AN: run(baseline inputs, data)
            AN-->>ORC: Estimates, inventory impact, ranked candidates, rule packs, trace
            ORC->>CMP: evaluate(candidates, run outputs, rule packs)
            CMP-->>ORC: Rule results per candidate
            ORC->>ORC: Select recommendation (highest-ranked compliant)
            ORC->>DOS: build_and_validate(run)
            DOS-->>ORC: Dossier, dossier_version, validation result
            alt validation passes
                ORC->>DB: Persist workspace, baseline variant, run, decision state transitions, audit entries (one transaction)
                ORC-->>API: Decision in PENDING_APPROVAL
            else validation fails
                ORC->>DB: Persist workspace, state at COMPLIANCE_CHECKED at most, audit the failure
                ORC-->>API: Error describing the validation failure
            end
        end
    end
    API-->>FE: Typed JSON response
    FE-->>Planner: Workspace, clarification panel, or coverage view
```

The exact partial-persistence behavior when the first run fails validation is part of ADR-22.

### 4.4 Sequence: workspace edit and automatic recalculation

```mermaid
sequenceDiagram
    actor User as Planner or Approver
    participant FE as Frontend workspace
    participant API as FastAPI route
    participant ORC as Decision Orchestrator
    participant WS as Simulation Workspace logic
    participant AN as Analyzer
    participant CMP as Compliance Engine
    participant DOS as Dossier Builder and Validator
    participant DB as Persistence and Audit

    User->>FE: Change a control
    FE->>FE: Debounce up to 400 ms, mark outputs "recalculating"
    FE->>API: PATCH /workspaces/{id}/variants/{vid}
    API->>ORC: edit_variant(workspace, variant, edits, actor, now)
    ORC->>ORC: Acquire per-variant lock (runs execute in order)
    ORC->>WS: validate_edit(edits, control catalog, dataset tables)
    alt invalid edit, unsupported control, or locked variant
        WS-->>ORC: Validation error naming the field
        ORC->>DB: Audit the rejected edit
        ORC-->>API: 422, or 409 for a locked decision variant
    else valid edit
        WS-->>ORC: Effective inputs with bases
        ORC->>AN: run(effective inputs, data)
        AN-->>ORC: Outputs + trace
        ORC->>CMP: evaluate(...)
        CMP-->>ORC: Rule results
        ORC->>DOS: build_and_validate(run)
        DOS-->>ORC: Dossier + dossier_version + validation result
        ORC->>WS: changed_outputs(previous run, new run)
        alt dossier or trace validation fails
            ORC->>DB: Audit the rejected edit, variant rolled back
            ORC-->>API: Error, variant unchanged
        else valid
            ORC->>DB: Persist variant overrides + immutable run + decision pointer if decision variant + audit (one transaction)
            ORC-->>API: New run
        end
    end
    API-->>FE: Run or error
    FE->>FE: Show outputs only if this is the latest response, highlight changed_outputs
```

### 4.5 Sequence: human approval and simulated execution

```mermaid
sequenceDiagram
    actor Approver
    participant FE as Frontend dossier view
    participant API as FastAPI route
    participant AUTH as Demo auth
    participant ORC as Decision Orchestrator
    participant CMP as Compliance Engine
    participant DB as Persistence and Audit

    Approver->>FE: Choose a compliant candidate
    FE->>API: POST /decisions/{id}/approve with candidate_id and dossier_version
    API->>AUTH: Shared approver check (FR-AUTH-06)
    alt no or invalid token
        AUTH-->>API: 401
        API->>ORC: Record refused attempt
        ORC->>DB: Audit
        API-->>FE: 401, state unchanged
    else role is not approver
        AUTH-->>API: 403
        API->>ORC: Record refused attempt
        ORC->>DB: Audit
        API-->>FE: 403, state unchanged
    else approver session
        API->>ORC: approve(decision, candidate, dossier_version, actor from session, now)
        ORC->>ORC: Acquire per-decision lock
        ORC->>DB: Load decision, current run, and dossier
        ORC->>ORC: Check state, candidate membership, and dossier_version match
        ORC->>CMP: Fresh server-side re-evaluation with current rule config
        alt any check fails
            ORC->>DB: Audit refusal
            ORC-->>API: 409 stale version or concurrent change, 403 or 422 non-compliant
        else all checks pass
            ORC->>DB: State to APPROVED, lock decision variant, audit (one transaction)
            ORC-->>API: Decision APPROVED
        end
    end
    API-->>FE: Response
    Approver->>FE: Execute
    FE->>API: POST /decisions/{id}/execute
    API->>AUTH: Shared approver check
    API->>ORC: execute(decision, actor, now)
    ORC->>DB: Require APPROVED, state to EXECUTED_SIMULATED with source = simulated, audit
    ORC-->>API: EXECUTED_SIMULATED, no external system called
```

Spec EC-ORC-01 allows either 403 or 422 for approving a non-compliant candidate. The single choice is ADR-15.

---

## 5. Component responsibilities and dependency boundaries

### 5.1 Responsibilities

All components below are deterministic unless stated otherwise. "Persists" means writing to application storage. "External" means network access outside the backend process.

| Component | Responsibility | Inputs | Outputs | Depends on | Deterministic | LLM | Persists | External |
|-----------|----------------|--------|---------|-----------|---------------|-----|----------|----------|
| **Scenario Interpreter** | Intake; facts with basis; keyword type suggestion; derivations; missing inputs, conflicts, clarification questions; processing answers | `ScenarioInput`, analyzer input schemas, keyword table, existing facts, clarification answers | `Scenario` with facts, type status, gaps, questions | Domain models; analyzer schemas passed in by the orchestrator | Yes | Optional proposals, only via the orchestrator and only after user confirmation (FR-LLM-06) | No | No |
| **Evidence Manager** | Evidence validation, immutability and supersession rules, verification rules, computing fact basis from linked evidence | Evidence records, links, verification requests | Validated records, computed bases | Domain models | Yes | Optional summaries via the orchestrator; validated, non-authoritative (FR-LLM-07) | No | No |
| **Analyzer Router** | Registry lookup; coverage decision; coverage report | `Scenario`, registry | Routing decision or coverage report | Analyzer registry, domain models | Yes | None | No | No |
| **Simulation Workspace logic** | Variant rules (max 10, baseline immutable, lock), edit validation against the control catalog and dataset tables, effective-input resolution, `changed_outputs`, comparison, reset | Variant, edits, control catalog, reference data, previous and new runs | Effective inputs or validation errors; diffs; comparison views | Domain models, analyzer control catalog | Yes | None | No | No |
| **TTCE** | Rules TT-00 to TT-10, TC-01 to TC-05, TQ-01 to TQ-03; estimate status | Route profiles, legs, disruptions, weather, capacity, rates, quotes, shipment | `TransportEstimate[]` with supporting inputs | Domain models | Yes | None | No | No |
| **Stock-out Clock** | Inventory projection and metrics (spec §8; `CLAUDE.md` §3) | Opening, demand, safety stock, arrival day, receipts | `InventoryImpact` with supporting inputs | Domain models | Yes | None | No | No |
| **Recovery Planner** | Builds candidates (transport alternatives, supply options), evaluates them with the Stock-out Clock, ranks with the six keys (`CLAUDE.md` §5) | Estimates, supply options, inventory inputs | `CandidateEvaluation[]` with ranks | Stock-out Clock, domain models | Yes | None | No | No |
| **Compliance Engine** | Rule-pack loading and selection; evaluation of every rule for every candidate | Candidates, run outputs, rule-pack config | `RuleResult[]`, compliant flags, `rule_set_version` | Domain models | Yes | None | No | No |
| **Dossier Builder and Validator** | Ten-section dossier, material-claim validation, `dossier_version` | Run outputs, rule results, recommendation, evidence, analyzer dossier content | `Dossier`, version hash, validation result | Domain models | Yes | Optional narrative via the orchestrator; non-authoritative | No | No |
| **transport_disruption analyzer** | Input schema, control catalog, coverage, required data, `run`, ranking keys, dossier content | Scenario or effective inputs, reference data | Typed outputs + trace | TTCE, Stock-out Clock, Recovery Planner, trace builders | Yes | None | No | No |
| **Decision Orchestrator** | Use cases, state machine, decision variant, recommendation selection, approval enforcement, transactions, audit, adapter calls | API requests (typed), session identity, injected time and IDs | Typed results and errors | All of the above; infrastructure | Yes; time and IDs are injected | Calls the optional LLM client outside the run pipeline | **Yes, the only one** | **Only it**, via adapters, and only for optional or deferred integrations |
| **Demo Authentication** | Login, logout, session lookup, role checks | Credentials from env, tokens | Session identity or 401 or 403 | Config | Yes | None | In-memory sessions only (see note) | No |
| **Optional LLM client and validators** | Calls SAP Generative AI Hub when verified and enabled; validates output | Text the user supplied, structured records | Validated, labelled, non-authoritative text, or a fallback | Config | Validators yes; the model itself no | It is the LLM boundary | No | Yes, but only when enabled after verification |

Note on demo sessions: demo authentication keeps sessions in backend memory as the spec requires (FR-AUTH-04). These are not application records and are not "persisted" in the sense of FR-ORC-11. Login and logout audit entries are still written by the orchestrator (FR-AUTH-08).

### 5.2 Dependency rules

These rules are enforced by code review and, where practical, by an automated import check (Recommended, ADR-27).

1. **Engines** (`engines/ttce`, `engines/stockout`) import only domain models and the standard library. They never import FastAPI, persistence, adapters, the orchestrator, or other components (Confirmed: `CLAUDE.md` §2.1; ARCH-11).
2. **Domain components** import domain models and, where the contract requires it, engines. They never import FastAPI, persistence, adapters, the LLM client, or the orchestrator.
3. **Analyzers** may compose engines and the Recovery Planner as pure library calls. They never call the Compliance Engine, the Dossier Builder, the Workspace, or the orchestrator.
4. **Only the orchestrator** imports persistence, the audit store, the Simulated Data Adapter, and the LLM client (Confirmed: FR-ORC-11, ARCH-07).
5. **The API layer** imports the orchestrator, demo authentication, and request and response models. It never imports engines or domain components directly.
6. **No component reads the system clock or generates random values.** The orchestrator injects timestamps and IDs; authentication generates session tokens, which never enter domain outputs (Confirmed: NFR-02).
7. **Every boundary is typed.** Each component's inputs and outputs are Pydantic models validated on entry and exit (Confirmed: spec §6.2).
8. **Shared core modules contain no scenario-, product-, event-, network-element-, or fixture-specific logic** (Confirmed: ARCH-01, ARCH-08; enforced by AC-20).
9. **LLM output never flows into engines, ranking, compliance, routing, state, basis labels, evidence status, or approval.** LLM fact proposals become facts only after explicit user confirmation through the clarification endpoint (Confirmed: FR-LLM-03, ARCH-10).

```mermaid
flowchart BT
    models["Domain models"]
    engines["Engines: TTCE, Stock-out Clock"]
    domain["Domain components: Interpreter, Evidence,<br/>Router, Workspace logic, Recovery Planner,<br/>Compliance, Dossier, analyzers"]
    orch["Decision Orchestrator"]
    infra["Infrastructure: persistence, audit,<br/>adapters, LLM client, config"]
    api["API layer + demo auth"]

    engines --> models
    domain --> engines
    domain --> models
    orch --> domain
    orch --> infra
    infra --> models
    api --> orch
    api --> models
```

---

## 6. Analyzer architecture

### 6.1 Registry

- The registry is an in-process mapping from `analyzer_id` to analyzer objects, built at application start-up (Recommended). It is exposed read-only through `GET /analyzers` (Confirmed: ARCH-02, FR-RTE-01).
- The production registry contains only `transport_disruption` (Confirmed: FR-RTE-01).
- Tests construct their own registry, which may include a test-only stub analyzer. The stub must never appear in the production registry (Confirmed: ARCH-03, AC-24). Building the registry from an explicit list in configuration, rather than by scanning packages, makes this easy to guarantee (Recommended, ADR-28).
- The registry also lists **recognized types without analyzers** (`tariff_change`, `supplier_outage`, `demand_shock`, `other`) so the router can name them in coverage reports. These are not capabilities (Confirmed: spec §4.4).

### 6.2 Analyzer contract

This follows spec §6.4 exactly.

| Element | Architectural role |
|---------|--------------------|
| `analyzer_id`, `version` | Recorded in routing decisions, runs, dossiers, and audit entries (ARCH-09, FR-AUD-02). |
| `scenario_types`, `subtypes` | Used by the router to find candidate analyzers. |
| `input_schema` | Drives intake validation, missing-input detection, clarification questions, accepted bases, and derivations (ARCH-04). |
| `control_catalog(scenario, data)` | Produces the workspace controls with enabled state and reasons, given the scenario and reference data (FR-WS-12). |
| `assess_coverage(scenario)` | Returns `supported`, `needs_input`, or `not_applicable` with reasons. Conflict checks that need analyzer-specific computation, such as a direct arrival day versus the TTCE arrival of the current route (FR-SEN-11, EC-SEN-15), happen here as pure calls (Recommended, ADR-29). |
| `required_data(scenario)` | Declares the adapter lookups. The orchestrator performs them and passes the data back (ARCH-07). |
| `run(inputs, data)` | Full recalculation returning estimates, inventory impact, candidate evaluations, ranking, rule-pack selection, and the calculation trace. |
| `ranking_keys` | Deterministic ranking policy. For `transport_disruption`, these are the six keys in `CLAUDE.md` §5. |
| `dossier_content(run)` | Typed claims for dossier sections 3 (baseline impact) and 4 (options comparison). |

Every operation is pure. Analyzers hold no mutable state between calls (ARCH-11).

### 6.3 The `transport_disruption` analyzer (MVP target, not implemented)

| Aspect | Design |
|--------|--------|
| Subtypes | `route_disruption`, `port_disruption`, `shipment_delay` (FR-TRN-01). |
| Input schema | As in spec §10.4: product, regulatory profile, affected shipment, current-plan arrival (direct, derived, or a route plan), inventory inputs, scheduled receipts, and optional shipment, mode, disruption, weather, temperature, option, quote, and override inputs. |
| Coverage | `needs_input` for missing required inputs or a missing regulatory profile. `not_applicable` for unsupported regulatory profiles (FR-TRN-06). |
| Run composition | (1) If a route plan exists, the TTCE estimates every route profile for the origin and destination, filtered by `mode_selection` on `mode_class` (FR-TRN-04). (2) The baseline arrival *A* comes from the direct or derived arrival, or from the TTCE estimate of the current plan (FR-TRN-03). (3) The Stock-out Clock produces the baseline impact. (4) The Recovery Planner builds transport-alternative candidates (each with its own *A*) and supply-option candidates (receipts against the baseline *A*), evaluates and ranks them (FR-TRN-05, FR-REC-01 to FR-REC-05). (5) The analyzer selects `gdp_cold_chain_demo` v2 for `gdp_cold_chain` (FR-TRN-06). |
| No route plan | Transport alternatives "Not available: no route plan in this scenario". Transport controls are disabled with that reason (FR-TRN-09). |
| Ranking | The six keys in `CLAUDE.md` §5. Candidates with unknown arrival are listed but not ranked. |
| Dossier content | Baseline impact and options comparison as typed claims with basis and trace references. |

### 6.4 Adding a future analyzer

To add an analyzer such as `tariff_change`, a developer would:

1. create `app/analyzers/<analyzer_id>/` implementing the contract;
2. add it to the registry list in configuration;
3. add rule packs, if any, under `app/compliance/rule_packs/`;
4. define its input schema and control catalog;
5. add its tests, golden fixtures, and acceptance tests.

No edit to the Interpreter, Router, Workspace, Compliance framework, Dossier Builder, Orchestrator, API, or frontend structure is needed. The frontend renders forms and controls from the schema and catalog. It may reuse the TTCE (ARCH-11).

`tariff_change`, `supplier_outage`, and `demand_shock` are **not implemented** and must not be presented as available (spec §4.3, §4.4). Until they exist, a confirmed scenario of those types ends in `COVERAGE_UNAVAILABLE`, and their controls stay disabled and labelled (FR-WS-11).

---

## 7. Data architecture

All entities and fields come from spec §7. This section shows how they relate and flow. It introduces no competing schema.

### 7.1 Entity relationships

```mermaid
erDiagram
    SCENARIO ||--o{ FACT : records
    SCENARIO ||--o{ CLARIFICATION_QUESTION : raises
    SCENARIO }o--o{ EVIDENCE_RECORD : references
    FACT }o--o{ EVIDENCE_RECORD : "links to"
    EVIDENCE_RECORD ||--o| EVIDENCE_RECORD : supersedes
    SCENARIO ||--|| DECISION : "shares id with"
    SCENARIO ||--o| WORKSPACE : "has, from DETECTED"
    WORKSPACE ||--|{ VARIANT : contains
    VARIANT ||--o{ RUN : produces
    RUN ||--o{ TRANSPORT_ESTIMATE : contains
    RUN ||--o{ INVENTORY_IMPACT : contains
    RUN ||--o{ RECOVERY_CANDIDATE : contains
    RECOVERY_CANDIDATE ||--o{ COMPLIANCE_RESULT : has
    RUN ||--|| CALCULATION_TRACE : stores
    RUN ||--|| DECISION_DOSSIER : stores
    DECISION ||--o| VARIANT : "decision variant"
    DECISION ||--o| RUN : "current run"
    DECISION ||--o{ AUDIT_ENTRY : "is recorded by"
```

| Entity | Defined in | Mutability |
|--------|-----------|------------|
| Scenario | Spec §7.3 | Mutable until routed (facts, questions, type status). Every change audited. |
| Fact | Spec §7.3 | Recommended: append facts and mark replaced facts as superseded, rather than overwriting, so that audit reconstruction stays simple (ADR-30). |
| Evidence Record | Spec §7.4 | **Immutable.** Corrections create superseding records (FR-EVD-03). Verification status changes are an exception the spec allows (FR-EVD-04). How to store them without mutating the original record is ADR-31. |
| Workspace | Spec §7.5 | Holds variant list and `decision_variant_id`. |
| Variant | Spec §7.5 | Baseline is immutable. Other variants change overrides through edits until locked. |
| Run | Spec §7.5 | **Immutable** (spec §6.6, §7.5). |
| Transport Estimate | Spec §9, FR-TTC-03 | Part of a run; immutable. |
| Inventory Impact | Spec §8, FR-CLK-04 to 06 | Part of a run; immutable. |
| Recovery Candidate | FR-REC-01, FR-REC-03 | Part of a run; immutable. |
| Compliance Result | FR-GDP-02 | Part of a run; immutable. Re-evaluation at approval is recorded in the audit entry, not written into the run. |
| Calculation Trace | FR-TRC-01 | Part of a run; immutable. |
| Decision Dossier | Spec §7.7 | Part of a run; immutable. |
| Decision | Spec §7.8 | State, decision variant, and current-run pointer change only through allowed transitions. |
| Audit Entry | FR-AUD-02 | **Append-only** (FR-AUD-03). |

### 7.2 Data flow through a run

```mermaid
flowchart LR
    facts["Confirmed facts<br/>baseline inputs"] --> eff["Effective inputs<br/>with bases"]
    overrides["Variant overrides<br/>user_provided or assumption"] --> eff
    evid["Evidence links"] --> eff
    ref["Simulated reference data<br/>basis simulated"] --> eff
    eff --> est["Transport estimates<br/>basis derived"]
    eff --> inv["Inventory impact<br/>basis derived"]
    est --> cand["Candidates and ranks"]
    inv --> cand
    cand --> comp["Compliance results"]
    comp --> rec["Recommendation"]
    est --> trace["Calculation trace"]
    inv --> trace
    cand --> trace
    comp --> trace
    rec --> trace
    trace --> dos["Dossier + dossier_version"]
    rec --> dos
```

### 7.3 `basis`, `source`, and `supporting_inputs`

- Every fact, input value, estimate, and material dossier claim carries a `basis`: `user_provided`, `verified_evidence`, `unverified_evidence`, `assumption`, `simulated`, `derived`, or `unknown` (Confirmed: spec §7.1, `CLAUDE.md` §8.1).
- Every record carries a `source`: `simulated`, `user_input`, `sap_hana_cloud`, `sap_genai_hub`, or `trace_workflow` (Confirmed; C-10 decided by the owner, 2026-10-31; D-E2 open, non-blocking). Data entering TRACE keeps its **direct** source; every computed or assembled record, including `Scenario`, `Workspace`, and `Variant`, carries a **propagated** source from its supporting inputs (`simulated` if any is simulated, else `user_input`), via the pure helper `models/provenance.py::propagate_source`. `trace_workflow` is reserved for workflow-only records with no data lineage. Configuration is not a data origin (spec §7.1).
- `derived` values carry `supporting_inputs`, meaning the input values with their bases plus formula or rule IDs, and a basis summary. Any derived output with a simulated supporting input is labelled SIMULATED ESTIMATE in the UI (Confirmed: spec §7.1, FR-TRC-03).
- **Architecture:** `basis`, `source`, and `supporting_inputs` are part of the shared domain models, so every component returns them by construction. The API never strips them (FR-API-20).

### 7.4 Evidence verification and immutability

- Evidence is created only by users and data adapters (FR-EVD-08). The Evidence Manager validates required fields and returns a validated record. The orchestrator persists it and the audit entry.
- Verification changes a record's status to `human_verified`, with verifier and time. It is audited. Simulated evidence can never be verified (FR-EVD-04).
- A fact's basis is computed from linked evidence at run time by the Evidence Manager (FR-EVD-06). Verifying or linking evidence for an input of the decision variant triggers a new run and a new dossier version (FR-EVD-07). The effect on other variants is not specified (ADR-23).

### 7.5 Immutable runs

A run stores:

- the effective-input snapshot with bases and references;
- the versions of the analyzer, `ttce-time-v1`, `ttce-cost-v1`, `ttce-quote-v1`, `clock_conventions_version` (`clock-v1`), `recovery_planner_version` (`recovery-planner-v1`), `compliance_engine_version` (`compliance-engine-v1`), `interpreter_derivation_version` (`sen-derivation-v1`), rule packs, and dataset;
- the outputs, the trace, the dossier and `dossier_version`, and `changed_outputs`;
- `created_by`, `created_at`, and `replay_of` (Should).

Runs are never updated or deleted (Confirmed: spec §6.6, §7.5). Replay (Should, FR-WS-08) re-executes a stored snapshot and compares. It never modifies the original.

### 7.6 Dossier versioning with SHA-256

`dossier_version` is the SHA-256 hash of the dossier's canonical JSON (Confirmed: FR-DOS-07). The source documents do not define two things, so the project owner approved ADR-09 on 2026-10-31 as ADR-09A (canonical JSON) and ADR-09B (hash scope):

1. **Canonical JSON form (ADR-09A, Confirmed by the owner).** UTF-8 encoding; object keys sorted recursively; no insignificant whitespace; floating-point values rejected, never coerced (integers only, `CLAUDE.md` §4.2); list order preserved, never sorted by the serializer. Lists must therefore already be in their documented order when they reach it (for example, ascending ID, P-21).
2. **Which content is hashed (ADR-09B, Confirmed by the owner; resolves the inconsistency below and C-01):
   - The dossier contains section 10 (audit history) and, in section 1, variant and run IDs (spec §7.7).
   - The spec also requires reset-to-baseline to reproduce the baseline run's `dossier_version` (FR-WS-06, AC-39, EC-WS-10), and identical inputs to give identical dossier versions (AC-15).
   - If run IDs, variant IDs, generation timestamps, or the growing audit history were hashed, those requirements could not hold. Every audited event, including a refused approval, would also change the version and could make approval impossible.
   
   **Decision (ADR-09B):** the hash projection includes sections 1 to 9 and the model and dataset versions. It excludes run IDs, variant IDs, timestamps, section 10 (audit history, rendered live from the audit log), any LLM-generated narrative, and the `dossier_version` field itself. **Rationale:** identical inputs give identical versions (AC-15), reset-to-baseline reproduces the baseline version (FR-WS-06, AC-39, EC-WS-10), and audit events or regenerated narrative cannot change the version and race an approval. Any change to sections 1 to 9 or to a version still produces a new `dossier_version` (FR-DOS-07).

### 7.7 Model and dataset version tracking

Each run and dossier records the analyzer ID and version, `ttce-time-v1`, `ttce-cost-v1`, `ttce-quote-v1` (V-1a), `clock_conventions_version` (`clock-v1`), `recovery_planner_version` (`recovery-planner-v1`), `compliance_engine_version` (`compliance-engine-v1`; G-1v), `interpreter_derivation_version` (`sen-derivation-v1`; SEN-DER-01, owner decision 2026-10-31), the rule-pack ID and version, and the dataset version (Confirmed: ARCH-09; the two values were approved by the owner on 2026-10-31). Trace entries cite rule IDs with their versions: `TT`/`TC`/`TQ` (`ttce-time-v1`, `ttce-cost-v1`), `CLK-01` to `CLK-08` (`clock-v1`), `REC-RANK-01` to `REC-RANK-07` and `REC-SELECT-01` (`recovery-planner-v1`), `CMP-AGG-01` (`compliance-engine-v1`), `SEN-DER-01` (`sen-derivation-v1`), and `GDP` (rule-pack version). `GET /health` exposes dataset and model versions (FR-API-19). Version strings are constants in the code of each engine, and in the version manifest of the dataset and each rule pack (Recommended).

---

## 8. Persistence and storage architecture

### 8.1 What must be persisted

| Record | Why | Write pattern |
|--------|-----|---------------|
| Scenarios and facts | Intake, clarification, idempotency (FR-SEN-14), duplicate-shipment check (FR-SEN-15) | Insert; facts appended |
| Clarification questions and answers | Audit and UI | Insert |
| Evidence records and verifications | Immutability, traceability | Insert only (verification: ADR-31) |
| Workspaces and variants | Workspace operation | Insert; variant overrides change until locked |
| Runs, with traces and dossiers | Immutable record of every recalculation; approval binding | **Insert only** |
| Decisions | State, decision variant, current run pointer | Guarded updates through allowed transitions |
| Audit entries | Accountability | **Append only** |
| Demo sessions | Authentication | **In memory only**, never persisted (FR-AUTH-04) |

Read-only and not written by TRACE: the simulated network dataset, rule-pack config, and keyword table. These are versioned files in the repository.

### 8.2 Storage requirements

1. Only the orchestrator writes (FR-ORC-11).
2. Runs and evidence records are immutable; the audit log is append-only (spec §6.6, FR-EVD-03, FR-AUD-03).
3. An audit write failure must prevent the associated transition or run from being committed (FR-AUD-04).
4. State transitions and run creation are atomic. Of two concurrent approve or reject requests, exactly one succeeds (FR-ORC-09).
5. Runs on a variant execute one at a time, in submission order (spec §6.6).
6. No external database service, and no network dependency (NFR-08; `CLAUDE.md` §1 rule 8).
7. Tests run with no external services (NFR-10).
8. The audit log may start as JSONL or SQLite (Confirmed: `CLAUDE.md` §7.5).

### 8.3 Options for application records (Pending Confirmation, ADR-05)

| Option | Strengths | Weaknesses |
|--------|-----------|------------|
| **A. In-memory only** (Python objects), audit in JSONL | Simplest; fastest | Data lost on restart. JSONL audit and in-memory state cannot share one atomic commit, so the FR-AUD-04 ordering must be hand-built (write audit first, then apply, and handle partial failure). |
| **B. JSON or JSONL files per record type** | Human-readable; no dependency | Multi-file writes are not atomic. Concurrency and append-only guarantees are hand-built and error-prone. |
| **C. SQLite via Python's built-in `sqlite3` module**, one local file, with the audit log as a table in the same database | Standard library, so no new dependency or service. ACID transactions give audit and state changes **one atomic commit**. Unique constraints serialize run sequence numbers. Triggers can reject `UPDATE` and `DELETE` on runs, evidence, and audit tables. An in-memory database works for tests. | Needs a small hand-written repository layer. JSON-in-SQLite design choices. Single-writer model, which suits the MVP. |

**Recommendation: Option C**, with Pydantic models stored as canonical JSON documents in a few tables keyed by ID. No ORM is needed. This status is **Pending Confirmation**. If the owner prefers JSONL for the audit log, as `CLAUDE.md` §7.5 also allows, the transaction strategy in §8.4 must change to "audit first, then commit", with explicit recovery handling.

### 8.4 Transaction boundaries (Recommended; depends on ADR-05)

- **One use case, one transaction.** Each orchestrator method computes everything in memory first (pure components), then opens one write transaction. In it, it checks preconditions again (state, versions, lock flags), writes the new or changed records and **all** related audit entries, and commits. If any write, including an audit insert, fails, the whole transaction rolls back and the API returns an error (FR-AUD-04, NFR-04).
- **Rejected requests are still audited.** A rejected edit, refused approval, or invalid transition writes its own small transaction containing only the audit entry, after the main work has been abandoned. If even that audit write fails, the API returns an error, and nothing else has been committed.
- **Guarded state updates.** State changes use conditional updates. For example, a decision moves to `APPROVED` only if it is still in `PENDING_APPROVAL` with the expected `dossier_version`. A request that loses a race finds no matching row and returns 409 (FR-ORC-09).
- **Immutability enforcement.** Database triggers reject updates and deletes on run, evidence, and audit tables, and the repository exposes no update or delete method for them.

### 8.5 Concurrency (Recommended, ADR-08 and ADR-17)

- **Single backend process.** Run one uvicorn worker. Demo sessions are in memory (FR-AUTH-04), and multi-instance sessions are out of scope (FR-AUTH-10). A single process also keeps the locks below meaningful.
- **Per-variant lock:** runs on a variant execute one at a time, in order (spec §6.6). Run `sequence` numbers are unique per variant.
- **Per-decision lock:** approve, reject, execute, decision-variant changes, and decision-variant runs for the same decision are serialized. The guarded update in §8.4 is the final safety net.
- Pure computation happens outside the write transaction, so locks are held only briefly.

### 8.6 Audit consistency

- Audit entries have a sequential ID (FR-AUD-02). With Option C, an autoincrement key assigned inside the same transaction gives a gap-free order for committed entries.
- The audit log alone must allow reconstruction of who did what, when, in which state and variant, with which versions and bases (NFR-12). Entries therefore carry `variant_id`, `run_id`, `dossier_version`, `rule_set_version`, and analyzer version where relevant.
- Events without a decision, such as logins or rejected scenario inputs without a valid ID, carry `decision_id = null` (Recommended; the spec does not say).

---

## 9. API architecture

### 9.1 Endpoint groups

All paths are from spec §10.15 and §10.17. The spec notes that "final paths may change, but each capability must exist and be tested". "Any role" means any valid demo session (FR-AUTH-07).

| Group | Endpoint | Req. | Priority | Auth |
|-------|----------|------|----------|------|
| Authentication | `POST /auth/demo-login` | FR-AUTH-03 | M | None |
| | `POST /auth/logout` | FR-AUTH-04 | M | Any role |
| | `GET /auth/me` | FR-AUTH-01, 04 | M | Any role |
| Scenarios | `POST /scenarios` | FR-API-01 | M | Any role |
| | `GET /scenarios/{id}` | FR-API-02 | M | Any role |
| | `POST /scenarios/{id}/withdraw` | FR-API-05 | M | Any role |
| Clarifications | `POST /scenarios/{id}/clarifications` | FR-API-03 | M | Any role |
| Evidence | `POST /scenarios/{id}/evidence` | FR-API-04 | M | Any role |
| | `POST /evidence/{id}/verify` | FR-API-04 | M | Any role |
| Analyzer registry | `GET /analyzers` | FR-API-06 | M | Any role |
| Network dataset | `GET /datasets/network` | FR-API-07 | M | Any role |
| Workspaces | `GET /workspaces/{id}` | FR-API-08 | M | Any role |
| | `GET /workspaces/{id}/compare?variants=…` | FR-API-11 | M | Any role |
| Variants | `POST /workspaces/{id}/variants` | FR-API-09 | M | Any role |
| | `PATCH /workspaces/{id}/variants/{vid}` | FR-API-09 | M | Any role |
| | `POST /workspaces/{id}/variants/{vid}/reset` | FR-API-09 | M | Any role |
| Runs | `GET /runs/{run_id}` | FR-API-10 | M | Any role |
| | `GET /workspaces/{id}/variants/{vid}/runs` | FR-API-21 | **S** | Any role |
| | `POST /runs/{run_id}/replay` | FR-API-21 | **S** | Any role |
| Decisions | `GET /decisions/{id}` | FR-API-13 | M | Any role |
| | `GET /decisions/{id}/dossier` | FR-API-13 | M | Any role |
| | `POST /decisions/{id}/decision-variant` | FR-API-12 | M | Any role (see note) |
| Approval and execution | `POST /decisions/{id}/approve` | FR-API-14 | M | **Approver** |
| | `POST /decisions/{id}/reject` | FR-API-15 | M | **Approver** |
| | `POST /decisions/{id}/execute` | FR-API-16 | M | **Approver** |
| Audit | `GET /decisions/{id}/audit` | FR-API-17 | M | Any role |
| Explanation | `POST /decisions/{id}/explanation` | FR-API-18 | **O** | Any role |
| Health | `GET /health` | FR-API-19 | M | None |

Notes:

- The spec does not restrict which role may change the decision variant. "Any role" follows FR-AUTH-07, but the owner may prefer to restrict it (ADR-32).
- **Gap:** no endpoint lists existing scenarios or decisions, so the frontend can only reopen IDs it already knows in the current session (ADR-20).
- **Gap:** no endpoint triggers the optional LLM fact proposals (FR-LLM-06) or evidence summaries (FR-LLM-07) (ADR-21).

### 9.2 Request and response validation

- Every request body, query parameter, and response is a Pydantic model. FastAPI rejects malformed requests with 422 before any handler runs (Confirmed: FR-SEN-01, FR-SEN-03, FR-WS-05 require 422 naming the field).
- Domain-level validation, such as unsupported controls, missing delay tables, or an assumption without a rationale, is done by the relevant pure component and returned to the API as a typed error mapped to 422 (Confirmed: FR-WS-11, FR-TTC-05, FR-SEN-10).
- Responses always include `source`, and `basis` (plus `supporting_inputs` for derived values) on every fact, estimate, and claim (FR-API-20).

### 9.3 Authentication and authorization

- A FastAPI dependency resolves `Authorization: Bearer <token>` to a session. A missing or malformed header, or an unknown or expired token, returns 401 (FR-AUTH-06, FR-AUTH-07).
- A separate `require_approver` dependency is shared by approve, reject, and execute. It runs **before** any state is read for change, returns 403 for non-approvers, and causes the refusal to be audited (FR-AUTH-06, FR-AUTH-08).
- Actor identity comes only from the session. Any user ID, role, or approver name in the body, query string, or other headers is ignored. Request models simply have no such fields, and extra fields are ignored or rejected (FR-AUTH-06, EC-AUTH-05, EC-AUTH-06). Tokens in query strings are never read (EC-AUTH-10).

### 9.4 Error responses and status codes

| Status | Used for | Source |
|--------|----------|--------|
| 401 | Missing, malformed, unknown, or expired session; failed login (one generic message) | FR-AUTH-03, FR-AUTH-06 |
| 403 | Non-approver on approve, reject, or execute; no approver configured. EC-ORC-01 also allows 403 for a non-compliant candidate (ADR-15). | FR-AUTH-06, FR-AUTH-09 |
| 404 | Unknown scenario, decision, workspace, variant, run, or evidence ID | **Not specified**; Recommended (ADR-16) |
| 409 | Idempotency conflict; open decision for the same shipment; stale `dossier_version`; lost concurrency race; edit to a locked decision variant | FR-SEN-14, FR-SEN-15, FR-ORC-09, FR-WS-15, EC-DOS-03 |
| 422 | Request or domain validation failure naming the field; unsupported control; missing delay table; more than 10 variants; assumption without rationale; required input set to `unknown` in the workspace | FR-SEN-01, FR-WS-02, FR-WS-05, FR-WS-11, FR-WS-13, FR-TTC-05 |
| 500 | Audit write failure or other internal failure; nothing committed | FR-AUD-04 says "returns an error"; the status code is Recommended (ADR-15) |

The error body format is not specified. Recommended: FastAPI's default validation body for 422, and a small consistent body for other errors with a stable error code and message, never containing secrets or stack traces (ADR-15).

### 9.5 Route handler pattern

```
route handler
  → Pydantic parses request            (422 on failure)
  → auth dependency resolves session   (401 or 403)
  → orchestrator.<use_case>(typed request, actor from session, injected clock and ID generator)
  → typed result → response model
  → typed domain error → status code (§9.4)
```

Handlers contain no calculations, no state decisions, and no persistence calls (NFR-13). `CLAUDE.md` §11 places routes in `app/main.py`. If that file grows, splitting the routes into FastAPI routers is a layout change that needs agreement (ADR-33).

---

## 10. Frontend architecture

### 10.1 Screens and navigation

| Screen or panel | Purpose | Main API calls | Source |
|-----------------|---------|----------------|--------|
| Login | Demo sign-in, labelled "Demo authentication — not production security" | `POST /auth/demo-login`, `GET /auth/me`, `POST /auth/logout` | FR-AUTH-01, FR-AUTH-05 |
| Scenario intake | Free text + structured form generated from the analyzer input schema; selection from the simulated network | `GET /analyzers`, `GET /datasets/network`, `POST /scenarios` | FR-UI-03 |
| Clarification panel | Answer with value, `unknown`, or assumption with rationale; confirm proposed facts and type | `GET /scenarios/{id}`, `POST /scenarios/{id}/clarifications` | FR-UI-04 |
| Coverage report view | Coverage report only; no recommendation or options | `GET /scenarios/{id}` | FR-UI-06 |
| Evidence panel | Add, view, link, and verify evidence | `POST /scenarios/{id}/evidence`, `POST /evidence/{id}/verify` | FR-UI-05 |
| **Simulation workspace (primary screen after routing)** | Input panel with grouped controls; transport alternatives table; timeline per alternative; inventory projection chart; compliance and recommendation panel; variant tabs, Compare, Reset to baseline | `GET /workspaces/{id}`, `PATCH`/`POST` variants, `GET /runs/{run_id}`, compare | FR-UI-01, FR-UI-02, FR-UI-08 to FR-UI-10 |
| Dossier view | All ten sections with basis labels; "Why?" trace panel | `GET /decisions/{id}/dossier`, `GET /runs/{run_id}` | FR-UI-07, FR-TRC-05 |
| Approval workflow | Approve (compliant only, approver only, shows `dossier_version`), Reject with reason, Execute | approve, reject, execute endpoints | FR-UI-11, FR-UI-12 |
| Audit trail | Decision audit entries in sequence order | `GET /decisions/{id}/audit` | FR-UI-13 |
| Run list with Replay | **Should** | FR-API-21 endpoints | FR-UI-18 |
| Run-history step-through | **Deferred**; not built in the MVP | — | FR-UI-19 |

After a scenario is routed (`DETECTED` or later), the app opens the simulation workspace as the primary screen (FR-UI-01).

### 10.2 Workspace composition

```mermaid
flowchart TB
    ws["WorkspaceScreen"]
    tabs["VariantTabs<br/>create, copy, select, Reset to baseline"]
    controls["ControlPanel<br/>generated from control catalog;<br/>disabled-with-reason and deferred controls"]
    alts["AlternativesTable<br/>mode class, route, transit, arrival, cost,<br/>status, rank, compliance, Why? link"]
    timeline["AlternativeTimeline"]
    chart["InventoryProjectionChart<br/>safety stock, breach, stock-out, arrivals"]
    comp["CompliancePanel + RecommendationPanel"]
    compare["CompareView<br/>2 to 4 variants incl. baseline"]
    why["WhyPanel<br/>trace rendering"]
    badges["SIMULATED DATA badge, disclaimers"]

    ws --> tabs
    ws --> controls
    ws --> alts
    ws --> timeline
    ws --> chart
    ws --> comp
    ws --> compare
    ws --> badges
    alts --> why
    chart --> why
    comp --> why
```

### 10.3 Data access, recalculation, and loading states

- **API client:** one module that wraps `fetch`, adds the Bearer token from memory, parses typed responses (TypeScript types mirroring the Pydantic models), and maps error statuses. Recommended: types are written by hand for the MVP, or generated from FastAPI's OpenAPI schema (ADR-34).
- **Automatic recalculation** (FR-WS-04, FR-UI-02):
  1. When a control changes, debounce edits for up to 400 ms.
  2. Mark all outputs "recalculating" immediately. Stale outputs are never presented as current.
  3. Send `PATCH /workspaces/{id}/variants/{vid}`. The response is the new run.
  4. Track a request counter per variant, and display only the response to the latest request. Older responses are ignored. The backend independently serializes runs per variant (spec §6.6, EC-WS-04).
  5. On 422 or 409, show the field error, keep the previous run displayed as current, and roll the control back to the variant's stored value.
- **Changed-output highlighting:** the run's `changed_outputs` keys map to UI elements, which are highlighted (FR-WS-09).
- **Variants and comparison:** variant tabs come from `GET /workspaces/{id}`. Compare calls `GET /workspaces/{id}/compare?variants=…` and renders the backend's comparison, without computing differences in the browser (FR-WS-07).
- **Reset:** `POST …/reset` returns a new run, which is displayed like any other (FR-WS-06).

### 10.4 State management (Pending Confirmation, ADR-12)

Recommended: React's built-in state (`useState`, `useReducer`, context) for the session token, current scenario and decision, workspace view, and in-flight request tracking. No additional state library at first, to avoid new frameworks without a concrete need (`CLAUDE.md` §1 rule 8). Alternatives such as a data-fetching cache library, Redux, or Zustand can be adopted later if complexity requires it.

Navigation between screens: Recommended to use simple in-app view state first. A routing library is a pending choice (ADR-13). Since the token lives only in memory, reloading returns to the login screen in any case (FR-AUTH-05).

### 10.5 Authority boundaries in the frontend

- Displays and formats backend values only. It never computes estimates, inventory metrics, rankings, compliance, recommendations, or dossier versions.
- Formatting rules come from the spec, for example "None in horizon", "Unbounded", "Unknown", and "inventory units (e.g., packs or pens)" (FR-UI-10).
- Disabling Approve for non-compliant candidates or non-approvers is convenience only. The backend enforces it (FR-UI-11).
- Basis, compliance, and estimate status are shown with text or icons, not color alone (FR-UI-16).
- Chart rendering technology is a pending choice: hand-written SVG or a charting library (ADR-14).

---

## 11. Security and governance architecture

| Control | Design | Source |
|---------|--------|--------|
| Demo authentication | Users and roles from `TRACE_DEMO_USERS`; passwords from `TRACE_DEMO_PASSWORD_<USER_ID>`. Constant-time password comparison. Opaque token of at least 32 random bytes from a cryptographically secure generator. In-memory sessions with an 8-hour expiry. Restart ends sessions. **Not production-grade security.** | FR-AUTH-01 to FR-AUTH-04 |
| Roles | `planner` and `approver`. Both may edit workspaces. Only `approver` may approve, reject, or execute. | FR-AUTH-02, FR-AUTH-06, FR-AUTH-07 |
| Bearer tokens | Held only in frontend memory; sent in the `Authorization` header; never in storage, cookies, or URLs; returned only in the login response; never logged. | FR-AUTH-05, FR-AUTH-08 |
| Server-side role validation | One shared approver dependency runs before any state change. Role and actor come only from the session. | FR-AUTH-06 |
| Fail closed | No users configured → nobody can sign in. No approver configured → approve, reject, and execute are unavailable. Health reports the configuration without listing users. | FR-AUTH-09 |
| Secrets | Only in environment variables or an untracked `.env`. `.env.example` lists names only. Never in code, fixtures, logs, docs, or responses. | NFR-05; `CLAUDE.md` §1 rule 6 |
| Network exposure and CORS | Backend binds to `127.0.0.1` by default. CORS allows only the configured frontend origin. | FR-AUTH-10 |
| Approval enforcement | No auto, timeout, bulk, or system-actor approval path exists in any code path. | FR-ORC-08 |
| Dossier-version-bound approval | Approval requires the current `dossier_version`; a stale version returns 409. Any input change creates a new version. The decision variant is locked after approval. | FR-ORC-04, FR-DOS-07, FR-WS-15 |
| Compliance enforcement | Every run evaluates every rule for every candidate. Approval re-evaluates compliance on the server with the current rule config. No flag, control, or LLM path can disable rules. | FR-CMP-03, FR-CMP-05, FR-ORC-04, EC-ORC-09 |
| Append-only audit | Written in the same transaction as the change it records; no update or delete operation exists; failure blocks the change. | FR-AUD-03, FR-AUD-04 |
| LLM governance | Disabled by default; non-authoritative; deterministic validators; no influence on decisions. | FR-LLM-01 to FR-LLM-09 |
| Prompt-injection resistance | Scenario descriptions and evidence text are stored as opaque text and never interpreted as instructions. | FR-SEN-02, EC-SEN-04 |

Out of scope for the MVP: SSO, password hashing at rest, password reset, account lockout or rate limiting, MFA, and sessions shared across multiple backend instances (FR-AUTH-10).

---

## 12. SAP integration architecture

| Category | Item | Status | Architectural position |
|----------|------|--------|------------------------|
| **Verified manually** | SAP AI Launchpad playground chat | Tested by hand **outside TRACE**. Not an integration. | None; no TRACE component depends on it. |
| **Optional future application-level integration** | SAP Generative AI Hub | **Not verified**: credentials, API calls, and connectivity from the TRACE backend are all unverified. Disabled by default (`TRACE_LLM_ENABLED=false`). | Optional LLM client behind an adapter boundary, called only by the orchestrator, outside the run pipeline. |
| **Deferred** | SAP HANA Cloud | Access not verified; no adapter exists | Future read-only adapter behind the same data-adapter interface as the Simulated Data Adapter. |
| **Deferred** | SAP ERP | None; outside MVP scope | None in the MVP. |
| **Deferred** | Live transport, weather, pricing, and disruption data | Not integrated | Future adapters (spec §9.8). Values would enter with their own `source` and basis. |

### 12.1 SAP Generative AI Hub boundary

- **Enablement gate:** the client is constructed only if `TRACE_LLM_ENABLED=true` **and** credentials exist in the environment. Even then, it must not be enabled for real use until the verification conditions in `CLAUDE.md` §10.2 are met: access confirmed, credentials in environment variables, and a standalone API connection check from the TRACE backend environment succeeds. A playground test does not count.
- **Inputs:** only text and structured records the user supplied. No secrets (FR-LLM-01).
- **Validators:** span and value checks for proposals; evidence-ID and number checks for summaries; number checks for explanations. Failed output is discarded, the fallback is used, and the failure is audited (FR-LLM-08).
- **Isolation:** never part of the run pipeline. Timeouts (default 10 s) and errors fall back to templates or "unavailable" (FR-LLM-02, FR-LLM-05).
- **No authority:** LLM output cannot influence quantitative results, ranking, compliance, routing, basis labels, evidence status, approval, or execution (FR-LLM-03, FR-LLM-09).
- **Tests:** the client is always mocked; live calls are never made in tests (`CLAUDE.md` §10.2, NFR-10).

### 12.2 SAP HANA Cloud boundary

The data-adapter interface used by the orchestrator is the extension point. A HANA adapter may be built only after the three conditions in `CLAUDE.md` §10.3 are met and recorded. It would start read-only, with integration tests marked `integration` and skipped without credentials (NFR-10).

The MVP works with no SAP connectivity: no outbound calls at start-up or at run time in the default configuration (NFR-08).

---

## 13. Error handling and failure architecture

Principle: **fail closed**. Any error in validation, routing, estimation, analysis, compliance, dossier validation, approval checks, or audit writes blocks the related transition or run (NFR-04).

| Situation | Detected by | Behavior | Source |
|-----------|-------------|----------|--------|
| Missing required inputs | Interpreter (via analyzer schema) | `NEEDS_CLARIFICATION` with questions; no runs | FR-SEN-08, FR-SEN-09 |
| Unknown values | Interpreter, engines | `unknown` stays unknown. Required inputs stay missing. Engines return `unknown` with a reason, never a guess. | FR-SEN-10, FR-TTC-04, `CLAUDE.md` §1 rule 5 |
| Required input set to `unknown` in the workspace | Workspace logic | 422, directing the user to clarification | FR-WS-13 |
| Unsupported scenario type | Router | `COVERAGE_UNAVAILABLE` with a coverage report | FR-RTE-04, FR-RTE-08 |
| Unsupported regulatory profile | Analyzer coverage | `not_applicable`, leading to coverage unavailable | FR-TRN-06, EC-RTE-07 |
| Unsupported or unavailable transport mode | TTCE | `unavailable` with a reason; not ranked | Spec §9.5 |
| Capacity restriction without a capacity-delay table | Workspace edit validation | 422; control disabled with reason | FR-TTC-05 |
| Weather on an element with no weather-delay table | Workspace edit validation | 422; control disabled with reason | FR-TTC-05 |
| Weather with a table but no (mode, condition) entry | TTCE | Accepted; transit unchanged; "not modelled" | FR-TTC-05, TT-03 |
| Estimation failure (unknown closure, missing travel time, `not_estimable` capacity) | TTCE | `transit_unknown` with a reason; listed, not ranked; dependent values unknown | Spec §9.5, EC-TTC-01, 05, 11 |
| Unexpected analyzer or engine exception | Orchestrator | Run not committed; state not advanced; error audited; no partial recommendation | FR-RTE-09 |
| Missing compliance information | Compliance Engine | Rule fails with `insufficient_data` | FR-GDP-04 |
| Missing or invalid rule pack | Compliance Engine | Stop before `COMPLIANCE_CHECKED`, or reject the run; no candidate compliant | FR-CMP-02 |
| Missing trace entry | Dossier Validator / run validation | Run fails validation | FR-TRC-04 |
| Dossier validation failure | Dossier Validator | Blocks `PENDING_APPROVAL`, or rejects the edit and rolls back the variant; audited | FR-DOS-02, FR-WS-14 |
| Stale dossier version | Orchestrator | 409; state unchanged | FR-ORC-04, EC-DOS-03 |
| Unauthorized approval attempt | Auth dependency | 401 or 403; state unchanged; audited | FR-AUTH-06 |
| Concurrent approval requests | Per-decision lock + guarded update | Exactly one succeeds; the other gets 409 | FR-ORC-09 |
| Invalid state transition | Orchestrator transition table | Error; nothing changes; attempt audited | FR-ORC-02 |
| Audit write failure | Persistence transaction | Nothing committed; error returned | FR-AUD-04 |
| Optional LLM timeout or failure | LLM client | Template fallback, or "unavailable"; decision and runs unaffected; failure audited without secrets | FR-LLM-02, EC-LLM-02 |
| LLM output fails validation | LLM validators | Discarded; fallback; audited | FR-LLM-08 |
| SAP integration unavailable | Not applicable in default config | MVP needs no SAP connectivity. If the LLM is enabled but unreachable, the fallback applies. | NFR-08 |

---

## 14. Deployment architecture

### 14.1 MVP deployment (local, hackathon)

```mermaid
flowchart LR
    browser["Browser<br/>on the same machine"]
    subgraph machine["Developer or demo laptop"]
        vite["Vite dev server<br/>frontend, development only"]
        uvicorn["uvicorn, single worker<br/>FastAPI backend, bound to 127.0.0.1"]
        envfile[".env, untracked<br/>demo users, passwords, flags"]
        data[("backend/app/data/simulated<br/>sim-network-v1, master data")]
        db[("Local persistence file<br/>pending ADR-05")]
    end
    browser --> vite
    browser -->|HTTP JSON, CORS-restricted origin| uvicorn
    uvicorn --> envfile
    uvicorn --> data
    uvicorn --> db
```

| Aspect | Design | Status |
|--------|--------|--------|
| Backend | `uvicorn app.main:app` from `backend/`, bound to `127.0.0.1` | Confirmed (`CLAUDE.md` §13; FR-AUTH-10) |
| Worker count | One worker | Recommended (ADR-08) |
| Frontend (development) | `npm run dev` (Vite dev server) | Confirmed (`CLAUDE.md` §13) |
| Frontend (demo) | Either the Vite dev server, or a production build served as static files by FastAPI (no new dependency) | Pending (ADR-18) |
| Frontend to backend | JSON over HTTP; CORS allows only the configured frontend origin | Confirmed (FR-AUTH-10) |
| Simulated dataset | Versioned files under `backend/app/data/simulated/`, loaded read-only at start-up by the Simulated Data Adapter | Location Confirmed (`CLAUDE.md` §11); file format Pending (ADR-10) |
| Health check | `GET /health`: liveness, active adapter, analyzer IDs, dataset and model versions, LLM enabled flag, auth configured flag, no secrets | Confirmed (FR-API-19) |
| Ports | Tool defaults (uvicorn and Vite) unless configured | Recommended |
| External services | None | Confirmed (NFR-08) |

### 14.2 Configuration and environment variables

| Variable | Purpose | Status |
|----------|---------|--------|
| `TRACE_LLM_ENABLED` | Enables optional LLM assistance; default `false` | Confirmed (spec §4.2) |
| `TRACE_DEMO_USERS` | Demo user IDs and roles | Confirmed (FR-AUTH-02) |
| `TRACE_DEMO_PASSWORD_<USER_ID>` | Demo password per user | Confirmed (FR-AUTH-02) |
| Frontend origin for CORS | Allowed origin | Required by FR-AUTH-10; **variable name pending** (ADR-35) |
| Persistence file path | Location of the local store | Pending (ADR-05, ADR-35) |
| LLM timeout | Default 10 s, configurable | Required by FR-LLM-02; **variable name pending** (ADR-35) |
| SAP Generative AI Hub credentials | Service credentials | **Names pending verification**; defined only once access is verified (`CLAUDE.md` §10.2) |

`.env.example` lists names only, never values (NFR-05).

---

## 15. Architecture Decision Register

Statuses: **Confirmed** (required by the source documents), **Recommended** (proposed here, not yet approved), **Pending Confirmation** (needs an owner decision, or resolves a source inconsistency).

| ID | Topic | Source requirement | Proposed approach | Alternatives | Trade-offs | Status |
|----|-------|--------------------|-------------------|--------------|------------|--------|
| ADR-01 | Overall style | No microservices or unnecessary infrastructure (`CLAUDE.md` §1 rule 8) | Modular monolith: one FastAPI process + one SPA | Microservices | Simplicity and atomicity vs. independent scaling, which is not needed | Confirmed |
| ADR-02 | Technology stack | `CLAUDE.md` §11 | Python 3.11+, FastAPI, Pydantic; React, TypeScript, Vite; pytest | — | — | Confirmed |
| ADR-03 | Functional core, orchestrator shell | FR-ORC-11, ARCH-07, NFR-02 | Pure components; only the orchestrator persists and calls adapters | Components with their own repositories | Testability and determinism vs. more orchestrator code | Confirmed |
| ADR-04 | Composition inside an analyzer run | Spec §6.2 ("collaborate only through the orchestrator") and §6.4 (`run` returns estimates and ranking) | Analyzer `run` calls TTCE, Stock-out Clock, and Recovery Planner as pure library calls. The orchestrator calls Compliance and Dossier separately. | Orchestrator calls every engine itself | Keeps analyzer-specific wiring in the analyzer (ARCH-03) vs. a stricter reading of "only through the orchestrator" | Recommended |
| ADR-05 | Persistence technology | Not specified; audit may be JSONL or SQLite (`CLAUDE.md` §7.5) | SQLite via stdlib `sqlite3`, one local file, audit in the same database, Pydantic JSON documents per table | In-memory + JSONL; JSON files | Atomic audit + state vs. small repository layer | **Approved** (owner, 2026-11-01) |
| ADR-06 | Transaction strategy | FR-AUD-04, FR-ORC-09 | One transaction per use case including all audit entries; separate audit-only transaction for refusals; guarded conditional updates | Audit-first ordering with recovery (needed if JSONL) | Simple fail-closed guarantee vs. depends on ADR-05 | **Approved** (owner, 2026-11-01) |
| ADR-07 | Audit storage | `CLAUDE.md` §7.5 | Table in the same SQLite database | JSONL file | Atomicity vs. human-readable file | **Approved** (owner, 2026-11-01) |
| ADR-08 | Process model and locks | FR-AUTH-04, FR-AUTH-10, spec §6.6 | Single uvicorn worker; per-variant and per-decision in-process locks | Multiple workers with database-level locking | Correct in-memory sessions and simple ordering vs. no horizontal scaling (not needed) | Recommended |
| ADR-09 | Dossier hash scope and canonical JSON | FR-DOS-07; spec §7.7 includes audit history and variant and run IDs; FR-WS-06, AC-15, AC-39 require reproducible versions | **ADR-09A:** UTF-8, recursively sorted keys, no insignificant whitespace, floats rejected, list order preserved. **ADR-09B:** hash sections 1–9 plus model and dataset versions; exclude run and variant IDs, timestamps, section 10, LLM narrative, and `dossier_version` itself (§7.6) | Hash everything (breaks reset equality and makes approval racy) | Correct reproducibility vs. a documented exclusion list | **Confirmed by the project owner, 2026-10-31** (resolves the source inconsistency and C-01) |
| ADR-10 | Dataset and config file format | "Versioned config" (FR-CMP-01, FR-SEN-05); dataset location (`CLAUDE.md` §11) | JSON files with a version manifest; Pydantic validation on load | YAML (adds a dependency) | No new dependency vs. less comment-friendly | Recommended |
| ADR-11 | Workspace ID | One workspace per scenario (spec §7.5); scenario and decision share an ID (spec §7.8) | Workspace ID equals scenario ID | Separate generated ID | Simpler URLs vs. less explicit | **Pending Confirmation** |
| ADR-12 | Frontend state management | Not specified | React built-in state and context | Data-fetching cache library, Redux, Zustand | No new dependency vs. more manual request tracking | **Pending Confirmation** |
| ADR-13 | Frontend navigation | Not specified | In-app view state | A routing library | No dependency vs. no deep links (token is in memory anyway) | **Pending Confirmation** |
| ADR-14 | Chart rendering | FR-UI-09 | Hand-written SVG for the projection chart | A charting library | No dependency vs. more code | **Pending Confirmation** |
| ADR-15 | Error body and specific status codes | 422/409/401/403 specified in places; audit failure "returns an error"; EC-ORC-01 allows 403 **or** 422 | Default FastAPI 422 body; small consistent error body elsewhere; 500 for audit or internal failure; pick one code for non-compliant approval | Problem-details style | Consistency vs. none | **Approved** (owner, 2026-11-01) |
| ADR-16 | Unknown IDs | Not specified | 404 | 422 | Conventional vs. none | **Approved** (owner, 2026-11-01) |
| ADR-17 | Sync vs. async handlers | Not specified | Synchronous handlers (FastAPI thread pool) with thread locks, since the work is short, CPU-bound, and uses blocking `sqlite3` | Async handlers with async locks and an async database driver (new dependency) | Simplicity vs. throughput (not needed) | **Approved** (owner, 2026-11-01) |
| ADR-18 | Serving the frontend for the demo | Not specified | Static build served by FastAPI, or the Vite dev server | Separate web server | No new infrastructure either way | **Pending Confirmation** |
| ADR-19 | Where FR-TTC-05 table validation lives | FR-TTC-05 phrases a pure engine requirement as "returns HTTP 422" | Validation in workspace edit validation against dataset tables, mapped to 422 by the API; the TTCE stays pure and reports "not modelled" for missing entries | Validate inside the TTCE | Engine purity vs. none | Recommended |
| ADR-20 | Listing scenarios or decisions | No list endpoint in spec §10.15 | None added; the frontend keeps IDs created in the session | Add `GET /scenarios` | Spec fidelity vs. usability after navigation | **Approved** (owner, 2026-11-01) |
| ADR-21 | Triggering optional LLM proposals and summaries | FR-LLM-06, FR-LLM-07 are Optional; no endpoint defined | Leave unbuilt until the LLM is verified; then define endpoints by spec update | Run during intake (conflicts with FR-LLM-05) | Avoids inventing endpoints | **Pending Confirmation** (gap) |
| ADR-22 | Exit from pre-approval states if no valid run succeeds | Spec §7.8 has no transition from `DETECTED`…`COMPLIANCE_CHECKED` to `WITHDRAWN` or `REJECTED` | Ask for a spec decision; until then, the decision stays in its state and further edits can produce a valid run | Add a withdraw transition | Spec fidelity vs. stuck decisions | **Approved** (owner, 2026-11-01) |
| ADR-23 | Evidence changes and non-decision variants | FR-EVD-07 covers only the decision variant | Other variants pick up the new basis at their next run; no automatic recalculation | Recalculate all affected variants | Fewer runs vs. temporarily stale non-decision variants | **Approved** (owner, 2026-11-01) |
| ADR-24 | Frontend test tooling | "Frontend tests only where meaningful" (`CLAUDE.md` §11) | Vitest for logic such as request sequencing and formatting | None | One dev dependency vs. untested UI logic | **Pending Confirmation** |
| ADR-25 | ID generation | Not specified; determinism requires injected IDs | Opaque random IDs generated by the orchestrator through an injectable generator; excluded from determinism comparisons and the dossier hash | Sequential integers | Unpredictable IDs vs. none | Recommended. **Exception approved by the owner (2026-10-31, T-1 / TID-1):** trace IDs are derived from the output pointer (`rt-` plus 32 hex digits of its SHA-256), are deterministic, and are included in the dossier hash through claim references. **Second exception (owner, 2026-10-31):** claim IDs are `cl-` plus 32 hex digits of SHA-256 of `"{section}|{key}"`, deterministic for the same reason |
| ADR-26 | Which runs carry a dossier | Spec §7.7 "every run of the decision variant" vs. FR-DOS-01 "in every run"; FR-WS-07 and FR-WS-14 need a dossier for every variant | Build and validate a dossier in every run | Only decision-variant runs | Consistent with FR-WS-07/14 vs. minor extra work | **Pending Confirmation** (source inconsistency) |
| ADR-27 | Enforcing dependency rules | §5.2 | Code review plus a simple automated import test in pytest | Third-party import-linter tool | No new dependency vs. less expressive | Recommended |
| ADR-28 | Registry construction | ARCH-03, AC-24 | Explicit list of analyzer classes in configuration; tests build their own registry | Automatic package discovery | Guarantees the stub is excluded vs. one more line per new analyzer | Recommended |
| ADR-29 | Analyzer-specific conflict checks | FR-SEN-11, EC-SEN-15 | Inside `assess_coverage` as pure calls; the Interpreter turns them into questions | Interpreter calls the TTCE | Keeps the Interpreter scenario-agnostic (ARCH-01) | Recommended |
| ADR-30 | Fact updates | Not specified | Append new facts and mark replaced ones superseded | Overwrite in place | Easier audit reconstruction vs. more rows | Recommended |
| ADR-31 | Storing evidence verification | Records immutable (FR-EVD-03) but verification changes status (FR-EVD-04) | Store verifications as separate append-only verification records; current status is derived | Mutate a status column | Strict immutability vs. one extra lookup | **Approved** (owner, 2026-11-01) |
| ADR-32 | Who may change the decision variant | Not restricted in spec (FR-API-12, FR-AUTH-07) | Any authenticated role, audited | Approver only | Spec fidelity vs. tighter governance | **Approved** (owner, 2026-11-01) |
| ADR-33 | Route module layout | `CLAUDE.md` §11: "main.py: FastAPI app and routes" | Keep routes in `main.py`; propose splitting into routers only if it grows | `app/api/` package | Layout fidelity vs. file size | **Approved** (owner, 2026-11-01) |
| ADR-34 | Frontend API types | FR-API-20 response shapes | Hand-written TypeScript types mirroring Pydantic models | Generated from OpenAPI (dev tool) | No tooling vs. drift risk | **Pending Confirmation** |
| ADR-35 | Additional environment variable names | Needed by FR-AUTH-10, FR-LLM-02, ADR-05 | Choose `TRACE_`-prefixed names when implementing; list in `.env.example` | — | — | **Pending Confirmation** |

---

## 16. Implementation mapping

### 16.1 Components to modules

This uses the repository structure in `CLAUDE.md` §11.

| Component | Module |
|-----------|--------|
| FastAPI API layer, route handlers | `backend/app/main.py` (ADR-33) |
| Pydantic domain models | `backend/app/models/` |
| Scenario Interpreter | `backend/app/interpreter/` (incl. versioned keyword table) |
| Evidence Manager | `backend/app/evidence/` |
| Analyzer Router and registry | `backend/app/router/` |
| `transport_disruption` analyzer | `backend/app/analyzers/transport_disruption/` (input schema, control catalog, coverage, run composition, dossier content) |
| TTCE | `backend/app/engines/ttce/` |
| Stock-out Clock | `backend/app/engines/stockout/` |
| Recovery Planner | `backend/app/recovery/` |
| Compliance Engine and rule packs | `backend/app/compliance/` and `compliance/rule_packs/gdp_cold_chain_demo_v2` |
| Simulation Workspace logic | `backend/app/workspace/` |
| Calculation trace builders | `backend/app/traces/` |
| Dossier Builder and Validator | `backend/app/dossier/` |
| Decision Orchestrator, state machine, approval, audit writer, persistence repository | `backend/app/orchestrator/`. Placing persistence here keeps "only the orchestrator persists" visible in the layout; it is not a separate top-level module (Recommended). |
| Demo authentication | `backend/app/auth/` |
| Optional LLM client, validators, templates | `backend/app/llm/` |
| Simulated Data Adapter (and future HANA adapter) | `backend/app/adapters/` |
| Simulated dataset | `backend/app/data/simulated/` |
| Fixtures (insulin, TF-1 scenario inputs) | `backend/tests/fixtures/` |
| Frontend | `frontend/src/`: screens, workspace components, API client, session context |

Configuration loading (environment variables, file paths) is not placed in `CLAUDE.md` §11. Recommended: a small `backend/app/config.py`, pending agreement with the layout (ADR-33).

### 16.2 Module dependency map

```mermaid
flowchart BT
    models["models"]
    stockout["engines/stockout"]
    ttce["engines/ttce"]
    traces["traces"]
    recovery["recovery"]
    compliance["compliance"]
    analyzer["analyzers/transport_disruption"]
    interp["interpreter"]
    evidence["evidence"]
    router["router"]
    workspace["workspace"]
    dossier["dossier"]
    adapters["adapters + data/simulated"]
    auth["auth"]
    llm["llm (optional)"]
    orch["orchestrator<br/>incl. persistence and audit"]
    api["main.py API"]

    stockout --> models
    ttce --> models
    traces --> models
    recovery --> stockout
    recovery --> models
    compliance --> models
    analyzer --> ttce
    analyzer --> stockout
    analyzer --> recovery
    analyzer --> traces
    interp --> models
    evidence --> models
    router --> models
    workspace --> models
    dossier --> models
    adapters --> models
    auth --> models
    llm --> models
    orch --> interp
    orch --> evidence
    orch --> router
    orch --> workspace
    orch --> analyzer
    orch --> compliance
    orch --> dossier
    orch --> adapters
    orch --> llm
    api --> orch
    api --> auth
```

The router depends on the registry abstraction, not on specific analyzers. The production registry list, in configuration, names `transport_disruption` (ADR-28).

### 16.3 Alignment with the build order (`CLAUDE.md` §12)

The architecture supports the agreed order without rearrangement. Each step depends only on earlier steps:

| Step | Builds | Depends on |
|------|--------|-----------|
| 1 Skeleton | `models/` core contracts, test harness | — |
| 2 Stock-out Clock | `engines/stockout/` | models |
| 3 TTCE | `engines/ttce/`, plus the parts of `data/simulated/` that TF-1 needs | models |
| 4 Recovery Planner | `recovery/` | Stock-out Clock, TTCE outputs |
| 5 Compliance Engine | `compliance/` + rule pack v2 | models, candidate outputs |
| 6 Interpreter, Evidence, Router | `interpreter/`, `evidence/`, `router/`, and the analyzer's input schema and coverage | models; the analyzer schema |
| 7 Traces, Dossier | `traces/`, `dossier/` | outputs of steps 2–5 |
| 8 Simulation Workspace | `workspace/`, plus the analyzer's `run` composition and control catalog | steps 2–7 |
| 9 Decision Orchestrator | `orchestrator/` incl. persistence and audit, `auth/` | steps 1–8 |
| 10 API | `main.py` routes | orchestrator, auth |
| 11 Frontend | `frontend/src/` | API |
| 12 Should items | Replay, run list, comparison appendix | steps 8–11 |
| 13 Optional LLM | `llm/` with mocks | orchestrator; verification for live use |
| 14 HANA adapter | `adapters/` | verification conditions |

Two clarifications, neither requiring a reordering:

1. The `transport_disruption` analyzer module is not its own step in `CLAUDE.md` §12. It is built incrementally: its input schema and coverage in step 6 (the router needs them), and its `run` composition and control catalog by step 8 (the workspace needs them). Steps 2–5 build the engines it composes.
2. Persistence and the audit store are not named as a separate step. They belong to step 9 (orchestrator). Workspace logic in step 8 is pure and testable without persistence.

---

## 17. Cross-check summary

| Check | Result |
|-------|--------|
| Components against spec §6 | All ten core components and all supporting components (spec §6.2, §6.3; `CLAUDE.md` §2.1) appear in §3 and §5. TTCE and the Analyzer Router are included. |
| Domain data against spec §7 | §7 uses only spec entities and fields. Two hashing questions are raised (ADR-09, ADR-26). |
| Workspace and orchestration against spec §10 | FR-WS, FR-ORC, FR-AUD, FR-TRC, FR-DOS mapped in §4, §5, §8, §13. Replay is Should and run-history navigation Deferred. |
| API against spec §10.15 | Every endpoint FR-API-01 to FR-API-21 is listed in §9.1 with its priority. Auth endpoints come from §10.17. Gaps: ADR-20, ADR-21. |
| Frontend against spec §10.16 | FR-UI-01 to FR-UI-19 mapped in §10, with priorities. |
| Authentication against spec §10.17 | FR-AUTH-01 to FR-AUTH-10 mapped in §9.3 and §11. |
| `CLAUDE.md` rules and layout | Determinism, no fabrication, no bypass, simulated-vs-real labelling, secrets, offline operation, layout (§16), and build order (§16.3). |
| Diagrams against text | Context, container, component, workflow, state, three sequences, data, deployment, and dependency diagrams match the written design. |
| Out-of-scope features | Tariff, supplier-outage, and demand-shock analyzers, live data, HANA, ERP, and run-history navigation are shown only as deferred or unsupported. Nothing is presented as implemented. |
| Golden values and conventions | Not restated or changed here; `CLAUDE.md` §3–§6 and §9 remain the single source. |
