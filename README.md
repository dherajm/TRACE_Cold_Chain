# TRACE: cold-chain disruption simulator and decision support

TRACE is an interactive, scenario-driven simulator for supply-chain disruptions, with evidence-backed decision support. It was built for the SAP Hackfest and focuses on pharmaceutical cold chains (2–8 °C products such as insulin).

A planner describes a disruption at runtime, such as a closed sea route, a port problem or a delayed shipment. TRACE then:

1. records what is known, and how well each fact is supported;
2. estimates transit time, arrival day and cost for each feasible transport alternative;
3. projects inventory and service impact (stock-out day, safety-stock breach, unmet demand);
4. ranks recovery candidates;
5. checks every candidate against a GDP cold-chain compliance rule pack;
6. produces a decision dossier that a human approver must sign off.

Every supported input can be changed in a simulation workspace. Each change recalculates every dependent output, and every step is written to an append-only audit log.

> **Simulated data.** All default data, all transport estimates and all execution in TRACE are simulated. TRACE has no live ETAs, prices, weather feeds or SAP system integrations. Values the planner types in are labelled `user_provided`. The UI shows a **SIMULATED DATA** badge whenever simulated values are displayed.

---

## Design principles

- **Deterministic core.** Routing, transit and cost estimation, inventory math, ranking, compliance, dossier generation, state transitions and approval are plain, testable Python. The same input always gives the same output: no randomness, no clock reads, no LLM calls.
- **The LLM assists but never decides.** Optional AI extraction can only *propose* facts from free text. Each proposal must quote its exact source span and be confirmed by the planner. The LLM never ranks, estimates, evaluates compliance or approves anything.
- **No bypass of compliance or approval.** A non-compliant candidate can never be approved. Approval is bound to a specific dossier version (a SHA-256 hash), and nothing is executed without a recorded human approval.
- **Nothing is invented.** Missing data produces "Unknown", a clarification question or a coverage report. TRACE never makes up quotes, durations, recovery options or default values for external events.
- **Provenance everywhere.** Every fact, estimate and dossier claim carries a basis (`user_provided`, `verified_evidence`, `unverified_evidence`, `assumption`, `simulated`, `derived` or `unknown`). A "Why?" panel shows the rule, its version and the inputs behind any displayed number.

---

## Architecture

```
Raw scenario input (free text and/or structured)
  → Scenario Interpreter        facts with basis, type suggestion, gaps
       ↺ clarification loop     (NEEDS_CLARIFICATION)
  → Analyzer Router             coverage check; unsupported type → coverage report
  → Simulation Workspace        baseline + what-if variants; each edit starts a run:
       → Transit-Time & Cost Engine (TTCE)   timelines, arrivals, costs per alternative
       → Stock-out Clock                     inventory projection per plan/candidate
       → Recovery Planner                    candidates, evaluation, ranking
       → Compliance Engine                   gdp_cold_chain_demo v2 (9 rules)
       → Dossier Builder / Validator         dossier + dossier_version (SHA-256)
  → Decision Orchestrator       state machine, decision variant, approval, audit

Cross-cutting: Evidence Manager, calculation traces, audit log, demo authentication,
optional AI-assisted intake
```

| Component | Responsibility |
|-----------|----------------|
| Scenario Interpreter | Runtime intake, keyword-based type suggestion, missing inputs, conflicts, clarification questions |
| Evidence Manager | Evidence records, human verification, fact bases computed from linked evidence |
| Analyzer Router | Matches the confirmed scenario type to a registered analyzer, or reports "coverage unavailable" |
| Simulation Workspace | Immutable baseline, up to 10 what-if variants, immutable runs, comparison, reset-to-baseline |
| Transit-Time & Cost Engine | Rules TT-00…TT-10 (closures, capacity, weather, travel, handling), TC-01…TC-05 (costs) and TQ-01…TQ-03 (quotes) |
| Stock-out Clock | Daily projection, days of cover, breach day, stock-out day, receipt-aware required quantities (CLK-01…CLK-08) |
| Recovery Planner | Candidates from transport alternatives and supply options, ranked by six ordered keys (REC-RANK-01…07) |
| Compliance Engine | Versioned rule pack `gdp_cold_chain_demo` v2: temperature, partner, transit, status and traceability rules |
| Dossier Builder / Validator | A decision dossier in which every material claim traces back to its inputs |
| Decision Orchestrator | The only component that persists data; enforces the state machine and dossier-bound approval |

**Analyzers.** `transport_disruption` is implemented and covers `route_disruption`, `port_disruption` and `shipment_delay`. `tariff_change`, `supplier_outage` and `demand_shock` are recognised so the router can say they are unsupported. They are not implemented.

**Decision lifecycle.**

```
RECEIVED → NEEDS_CLARIFICATION → RECEIVED
RECEIVED → COVERAGE_UNAVAILABLE → RECEIVED
RECEIVED → DETECTED → ASSESSED → OPTIONS_GENERATED → COMPLIANCE_CHECKED → PENDING_APPROVAL
PENDING_APPROVAL → APPROVED → EXECUTED_SIMULATED
PENDING_APPROVAL → REJECTED
RECEIVED | NEEDS_CLARIFICATION | COVERAGE_UNAVAILABLE → WITHDRAWN
```

---

## Tech stack

- **Backend:** Python 3.11+, FastAPI, Pydantic v2, SQLite (standard library), pytest
- **Frontend:** React 19, TypeScript, Vite, Vitest
- **Offline by default:** with the default configuration the backend makes no outbound network calls and needs no credentials.

## Repository layout

```
.
├── .env.example                 # environment variable names only (no values)
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app factory
│   │   ├── api/                 # HTTP routes, views, error mapping
│   │   ├── models/              # Pydantic contracts (basis, source, traces, …)
│   │   ├── interpreter/         # Scenario Interpreter
│   │   ├── evidence/            # Evidence Manager
│   │   ├── router/              # Analyzer registry and router
│   │   ├── analyzers/transport_disruption/
│   │   ├── engines/ttce/        # Transit-Time and Cost Engine
│   │   ├── engines/stockout/    # Stock-out Clock
│   │   ├── recovery/            # Recovery Planner
│   │   ├── compliance/          # Compliance Engine + rule_packs/gdp_cold_chain_demo_v2.json
│   │   ├── workspace/           # variants, runs, comparison, reset
│   │   ├── traces/              # calculation traces
│   │   ├── dossier/             # builder, canonical JSON, validator
│   │   ├── orchestrator/        # state machine, approval, audit, SQLite persistence
│   │   ├── auth/                # demo authentication
│   │   ├── llm/                 # optional AI-assisted intake (off by default)
│   │   ├── adapters/            # simulated data adapter
│   │   └── data/simulated/sim-network-v1/   # simulated network dataset
│   └── tests/                   # unit, contract, regression, API, architecture, e2e
└── frontend/
    ├── public/examples/         # loadable example scenarios (insulin, TF-1)
    └── src/
        ├── api/                 # typed API client
        ├── screens/             # Login, Intake, Workspace, Dossier, Audit, Status
        ├── components/          # workspace widgets, comparison view
        ├── lib/                 # formatting, lifecycle, rule helpers
        └── session/             # in-memory session context
```

---

## Getting started

### Prerequisites

- Python 3.11 or newer
- Node.js 20.19+ or 22.12+

### 1. Configure demo users

Demo accounts come only from environment variables. No defaults are committed. Copy `.env.example` to `.env` (it is git-ignored) and fill in:

- `TRACE_DEMO_USERS`: comma-separated `user_id:role` pairs, for example `planner1:planner,approver1:approver`
- one `TRACE_DEMO_PASSWORD_<USER_ID>` variable per user, for example `TRACE_DEMO_PASSWORD_PLANNER1` and `TRACE_DEMO_PASSWORD_APPROVER1`, with passwords you choose

Then export them into your shell:

```bash
set -a; . ./.env; set +a
```

If no users or no approver are configured, sign-in or approval is unavailable. The app fails closed.

### 2. Run the backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`GET http://127.0.0.1:8000/health` reports the data adapter, analyzers, dataset and rule versions, and whether auth is configured.

### 3. Run the frontend

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. Use `localhost`, not `127.0.0.1`, because the backend's CORS origin is `http://localhost:5173` by default. To point the UI at another backend, set `VITE_API_BASE`.

### Configuration

All variables are optional except the demo users. An empty value means "use the default".

| Variable | Default | Purpose |
|----------|---------|---------|
| `TRACE_ENV` | `local` | Environment name |
| `TRACE_HOST` / `TRACE_PORT` | `127.0.0.1` / `8000` | Bind address |
| `TRACE_DB_PATH` | `./trace.sqlite3` | SQLite database (decisions, runs, audit) |
| `TRACE_DATA_DIR` | `app/data/simulated/sim-network-v1` | Simulated network dataset |
| `TRACE_CORS_ORIGIN` | `http://localhost:5173` | The single allowed browser origin |
| `TRACE_DEMO_USERS` | none | `user_id:role` pairs (`planner`, `approver`) |
| `TRACE_DEMO_PASSWORD_<USER_ID>` | none | Password for each demo user |
| `TRACE_LLM_ENABLED` | `false` | Turns on AI-assisted intake |
| `TRACE_LLM_TIMEOUT_SECONDS` | `10` | Timeout for the extraction call |

### Optional: AI-assisted intake

With `TRACE_LLM_ENABLED=true`, the **Analyze disruption** button sends the planner's free-text description to a local OpenAI-compatible server (LM Studio) at `http://127.0.0.1:1234/v1`, using whichever model is loaded. The model may only propose facts for fields the analyzer declares. Each proposal must cite an exact substring of the description, and deterministic validators check it before the planner sees it. The planner confirms or discards every proposal. If the model is disabled or unreachable, manual configuration works exactly the same.

No SAP Generative AI Hub or SAP HANA Cloud integration is implemented. SAP AI Launchpad was tried by hand, outside TRACE. That is not an integration.

---

## Demo walkthrough

These steps use the two example scenarios that ship in `frontend/public/examples/`. You can do them with the network disconnected.

| # | Step | What you should see |
|---|------|---------------------|
| 1 | Sign in as the planner | The header shows the user, the role and "demo auth" |
| 2 | Intake: load **Delayed insulin shipment** and submit | State `PENDING_APPROVAL`, facts with basis labels |
| 3 | Workspace: baseline | Inventory chart with a safety-stock line; 10 days of cover, breach Day 9, stock-out Day 11, 420 units unmet |
| 4 | Recovery options | Ranks OPT-B, OPT-A, OPT-C. **OPT-A recommended**; OPT-B is ranked first but fails `GDP-PARTNER-01` (supplier not qualified) |
| 5 | Controls | Unsupported controls are disabled with a reason; the baseline is locked |
| 6 | New variant: set daily demand to 500 and apply | New run: breach Day 7, stock-out Day 9, 1,300 units unmet; changed outputs highlighted |
| 7 | Click "Why?" on any derived value | The rule ID, its version and the inputs with their bases |
| 8 | Compare the baseline and the variant | The input differences and the candidates side by side |
| 9 | Open the dossier as the planner | Claims with bases; Approve and Reject are disabled because an approver is required |
| 10 | Sign in as the approver and open the decision | Approve is enabled for compliant candidates; Reject requires a reason |
| 11 | Approve, then Execute | `APPROVED`, then `EXECUTED_SIMULATED` (no external system is called) |
| 12 | Audit trail | Append-only entries from submission to simulated execution, including refused attempts |
| 13 | Load **Route closure with mode alternatives (TF-1)** | Simulated air, sea–air, rail, Cape and Suez alternatives with the SIMULATED DATA badge. Air is recommended. Road is unavailable |

### Reference results

**Insulin fixture.** Opening stock 4,200 units, demand 420 units a day, safety stock 840 units, delayed shipment arriving at the start of Day 12.

| Metric | Value |
|--------|-------|
| Days of cover | 10 |
| Safety-stock breach day | Day 9 (Day 8 ends exactly at 840, which is not a breach) |
| Stock-out day | Day 11 (420 units unmet) |
| Extra units to avoid a stock-out | 420, needed by the start of Day 11 |
| Extra units to stay at or above safety stock | 1,260, needed by the start of Day 9 |

**TF-1 transport fixture.** 5,000 units, Red Sea segment closed for 14 days from Day 1, EUR costs, current plan Suez.

| Alternative | Transit (h) | Arrival | Unmet before arrival | Cost (EUR) | Rank |
|-------------|-------------|---------|----------------------|------------|------|
| Air | 90 | Day 5 | 0 | 13,675.00 | 1 (recommended) |
| Sea–air | 430 | Day 19 | 3,000 | 10,600.00 | 2 |
| Rail | 552 | Day 24 | 5,500 | 6,400.00 | 3 |
| Cape of Good Hope | 864 | Day 37 | 12,000 | 5,160.00 | 4 |
| Suez (current plan) | 888 | Day 38 | 12,500 | 4,500.00 | 5 |
| Road | n/a | n/a | n/a | n/a | unavailable |

All TF-1 values are simulated and uncalibrated. They illustrate the model and are not real carrier performance.

---

## Ranking and compliance rules

Candidates are ranked by these keys, in order:

1. prevents a stock-out;
2. maintains safety stock;
3. lower total unmet demand before the affected shipment arrives;
4. earlier arrival day;
5. lower cost (an unknown cost ranks after every known cost);
6. candidate ID, by Unicode code point.

Ranking never removes a candidate. The recommendation is the **highest-ranked compliant** candidate, and the approver may choose any compliant one.

The `gdp_cold_chain_demo` v2 rule pack evaluates all nine rules for every candidate in every run:

| Rule | Check |
|------|-------|
| GDP-TEMP-01 | Every leg has a temperature-control unit validated for 2–8 °C |
| GDP-TEMP-02 | No declared excursion at or below 0 °C (freezing) |
| GDP-TEMP-03 | Continuous temperature monitoring with records |
| GDP-TEMP-04 | Expected ambient range lies within each unit's validated range, and no excursion outside 2–8 °C |
| GDP-PARTNER-01 | Every carrier and supplier is qualified |
| GDP-PARTNER-02 | Every handling node or site is GDP-authorised |
| GDP-TRANSIT-01 | Temperature-control unit usage hours are within its validated duration |
| GDP-STATUS-01 | Stock is released (not quarantined, rejected or recalled) |
| GDP-TRACE-01 | Batch or lot traceability is maintained end to end |

Missing data counts as a **fail** (`insufficient_data`), never as a pass.

> **Not validated regulatory logic.** These rules are a hackathon demonstration aligned with the intent of the EU GDP guidelines. Their thresholds are illustrative model assumptions. A real deployment would need review by a qualified Responsible Person or QA function.

---

## Testing

```bash
cd backend && pytest
```

```bash
cd frontend && npx vitest run
```

The backend suite covers unit, contract, regression (golden values), API, architecture and end-to-end tests. That includes safety tests showing that compliance cannot be skipped, that approval cannot be forged or made against a stale dossier version, and that unsupported controls are rejected. Tests never call a live LLM: tests marked `genai_live` are excluded by default.

## API overview

| Area | Endpoints |
|------|-----------|
| Auth | `POST /auth/demo-login`, `POST /auth/logout`, `GET /auth/me` |
| Intake | `POST /intake/extract`, `POST /scenarios`, `GET /scenarios/{id}`, `POST /scenarios/{id}/clarifications`, `POST /scenarios/{id}/withdraw` |
| Evidence | `POST /scenarios/{id}/evidence`, `POST /evidence/{id}/verify` |
| Reference data | `GET /analyzers`, `GET /datasets/network` |
| Workspace | `GET /workspaces/{id}`, `POST /workspaces/{id}/variants`, `PATCH /workspaces/{id}/variants/{vid}`, `POST /workspaces/{id}/variants/{vid}/reset`, `GET /workspaces/{id}/compare`, `GET /runs/{run_id}` |
| Decisions | `GET /decisions/{id}`, `GET /decisions/{id}/dossier`, `POST /decisions/{id}/decision-variant`, `POST /decisions/{id}/approve`, `POST /decisions/{id}/reject`, `POST /decisions/{id}/execute`, `GET /decisions/{id}/audit` |
| Health | `GET /health` |

Interactive OpenAPI docs are turned off on purpose: they load assets from a CDN, and TRACE runs offline.

---

## Known limitations

- **Simulated transport model.** The model is not calibrated against real carriers. It checks departure-side weather only and checks closures and capacity at leg boundaries only. It has no schedules, cut-offs, booking capacity or time zones.
- **Costs not modelled.** Duties and tariffs, taxes, insurance, demurrage and detention, storage during waits, volumetric weight, and currency conversion are always listed as "not modelled". Costs in different currencies are never compared.
- **Demo authentication only.** Sessions are held in memory with an 8-hour expiry. This is not production security.
- **Not built yet.** Run replay, run-history navigation, the tariff, supplier-outage and demand-shock analyzers, SAP integrations, and live data feeds.
