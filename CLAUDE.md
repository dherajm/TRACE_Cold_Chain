# CLAUDE.md: TRACE

TRACE is an interactive, scenario-driven supply-chain disruption simulator and evidence-backed decision-support system, built for the SAP Hackfest. A user describes a disruption at runtime. TRACE then:

1. records what is known and how well it is supported;
2. estimates transit time, arrival, and cost for feasible transport alternatives;
3. projects the inventory and service impact;
4. ranks recovery candidates;
5. checks them against compliance rules;
6. produces a decision dossier that a human must approve.

Every supported input can be changed in a simulation workspace. Each change recalculates every dependent output, and every step is audited.

This file is the working agreement for anyone, human or AI, contributing to this repository. Read it before making changes.

**Relationship to the spec.** Detailed requirements, data models, edge cases, and acceptance criteria live in `docs/PRODUCT_SPEC.md` (referred to below as "spec"). This file is authoritative for engineering rules, calculation conventions, ranking rules, and canonical golden values. The two must agree. If they ever disagree, stop, correct both in the same pull request, and explain the change. Never resolve a disagreement silently in code.

---

## 1. Non-negotiable rules

1. **Deterministic core.** These are plain, testable Python and give the same output for the same input every time: scenario-type suggestion, routing, transit and cost estimation, inventory calculations, candidate evaluation and ranking, compliance decisions, dossier generation and validation, state transitions, and approval enforcement. No randomness, no clock reads (timestamps are injected), and no LLM calls in these paths.
2. **The LLM assists. It never decides.** SAP Generative AI Hub is optional and disabled by default. When enabled and verified, it may only do three things (spec §10.14):
   - propose facts from free text, which a user must confirm before use;
   - summarize evidence the user attached, citing evidence IDs;
   - write plain-language explanations.
   
   Its outputs pass deterministic validators. It never selects an analyzer, answers clarification questions for the user, sets a basis label, verifies evidence, produces estimates, ranks, evaluates compliance, approves, or executes.
3. **No bypass of compliance or approval.** No code path, flag, environment variable, API parameter, workspace control, or prompt may skip the Compliance Engine or human approval. A non-compliant candidate can never be approved. Nothing is executed without a recorded human approval of a specific dossier version.
4. **Simulated vs. real must be explicit.** Keep three states distinct:
   - **Simulated:** all MVP default data, all transport estimates by default, and all execution. Users may supply quotes or data, which carry their own basis (`user_provided`, or evidence-based when linked; §8). User-supplied values are not live data.
   - **Access verified manually outside TRACE:** currently only SAP AI Launchpad playground chat.
   - **Verified application-level integration:** none yet.

   Every record carries its provenance, and the UI visibly labels simulated data and simulated estimates. Never describe simulated behavior, simulated estimates, or manual playground access as live data or an SAP integration.
5. **Never fabricate.** Missing data or model coverage produces "Unknown", a clarification question, or a coverage report:
   - Never supply default values for external events (for example, how long a named closure or strike lasts).
   - Never invent evidence, quotes, rates, live ETAs, weather or climate effects, recovery options, or transport alternatives.
   - Never estimate a value whose required inputs or model rules are missing.
6. **No secrets in the repo.** Credentials, tokens, service keys, demo passwords, and connection strings come from environment variables or a local untracked `.env`. Never hardcode them in code, tests, fixtures, docs, or commit messages, and never print them in logs.
7. **Do not claim what is not done.** A feature counts as "working" only when it is implemented, covered by tests, and those tests pass. When reporting progress, say exactly what was run and what passed. If something is stubbed, simulated, or untested, say so.
8. **Build incrementally and keep it simple.** One component at a time, each with its tests, before moving on. Prioritize one working interactive transport-disruption simulator with transparent estimates over many incomplete features. Do not add frameworks, services, queues, databases, or abstractions until a concrete need exists.

---

## 2. Architecture

### 2.1 Components (spec §6.2)

Components may be implemented as cooperating agents. They collaborate only through the Decision Orchestrator. Quantitative results and pass/fail compliance decisions come only from deterministic components and are validated at every boundary.

| Component | Responsibility | Deterministic? | LLM use |
|-----------|----------------|----------------|---------|
| **Scenario Interpreter** (formerly Disruption Sentinel) | Runtime intake (free text and/or structured), facts with basis, keyword-based type suggestion, missing inputs, conflicts, clarification questions | Yes | Optional fact proposals, confirmed by a user |
| **Evidence Manager** | Evidence records, human verification, computing fact bases from linked evidence | Yes | Optional summaries, validated and non-authoritative |
| **Analyzer Router** | Coverage check against registered analyzers; coverage report when none applies | Yes | None |
| **Simulation Workspace** | Baseline and what-if variants, immutable runs, automatic recalculation, comparison, reset-to-baseline | Yes | None |
| **Transit-Time and Cost Engine (TTCE)** | Timelines, arrivals, and cost breakdowns per transport alternative | Yes | None |
| **Stock-out Clock** (Inventory Impact Engine) | Inventory projection and metrics for a given arrival day and receipts | Yes | None |
| **Recovery Planner** (Recovery Option Engine) | Candidates (transport alternatives and supply options), evaluation, ranking | Yes | None |
| **Compliance Engine** | Versioned rule packs; MVP: `gdp_cold_chain_demo` v2 | Yes | None |
| **Dossier Builder and Validator** | Decision dossier, `dossier_version`, validation of every material claim | Yes | Optional narrative, validated and non-authoritative |
| **Decision Orchestrator** | State machine, decision variant, approval, audit; the only component that persists data or calls adapters | Yes | None |

Rules that apply to every component:

- Contracts are typed Pydantic schemas.
- Engines are pure functions and receive data as arguments.
- The TTCE and the Stock-out Clock are reusable engines with no analyzer-specific state.

### 2.2 Analyzers (spec §4.4, §6.4, §6.5)

- Analyzers are pluggable, versioned, and registered. Each declares its scenario types, input schema, control catalog, coverage check, rule-pack applicability, ranking keys, and dossier content. Adding an analyzer must not require edits to shared core modules.
- **MVP target: `transport_disruption` is the only analyzer.** It covers the subtypes `route_disruption`, `port_disruption`, and `shipment_delay`. It is not yet implemented.
- **`tariff_change`, `supplier_outage`, and `demand_shock` are unsupported.** They are recognized types only, so that the router can report "coverage unavailable". Never describe them as working, and never show tariff controls as active.
- Routing starts only after the user declares or confirms the scenario type. The router never falls back to a "closest" analyzer.

### 2.3 Pipeline (spec §6.1)

```
Raw scenario input (free text and/or structured, at runtime)
  → Scenario Interpreter            facts with basis, type suggestion, gaps
       ↺ clarification loop (NEEDS_CLARIFICATION)
  → Analyzer Router                 coverage check
       ↳ no suitable analyzer → coverage report (COVERAGE_UNAVAILABLE); no recommendation
  → Simulation Workspace            baseline + what-if variants; each accepted edit starts a run:
       → TTCE                       transport alternatives: timelines, arrivals, costs
       → Stock-out Clock            inventory impact per plan or candidate
       → Recovery Planner           candidates, evaluation, ranking
       → Compliance Engine          rule packs (gdp_cold_chain_demo v2)
       → Dossier Builder/Validator  dossier + dossier_version
  → Decision Orchestrator           decision variant, state machine, approval, audit

Cross-cutting: Evidence Manager, calculation traces, audit log, demo authentication,
optional LLM assistance
```

---

## 3. Inventory calculations: Stock-out Clock (spec §8)

These conventions are versioned as `clock_conventions_version = "clock-v1"`, and they bind the Stock-out Clock for every scenario.

### 3.1 Conventions (must be explicit in code and tested)

- **Units:** inventory units (e.g., packs or pens), not International Units (IU) of insulin. The UI labels quantities as "inventory units", never "IU" or "SKUs".
- Day 1 is the first day of the horizon (the analysis start). Opening inventory is on hand at the start of Day 1.
- **Arrival day *A*:** the affected shipment's arrival day for the plan being evaluated. It comes from one of three places:
  - a directly supplied or derived `new_arrival_day`, where `original_arrival_day + delay_days` counts as derived;
  - the TTCE estimate for the current route plan;
  - a transport alternative's own estimated arrival.
  
  If *A* is unknown, the inventory impact for that plan is reported as "Unknown" with the reason. It is never computed from a guessed *A*.
- **Assessment horizon:** Day 1 through Day *A* − 1. For the insulin fixture, that is Days 1–11. When *A* = 1, the horizon is empty: no days are projected, and no shortfall can occur before arrival.
- Demand is constant and consumed during each day.
- **Receipt timing:** an inbound shipment is received at the *start* of its arrival day and can serve that day's demand. This is a named parameter (`receipt_timing = start_of_day`), not a hidden assumption. Scheduled receipts follow the same rule: a receipt on Day *d* is available at the start of Day *d*, before that day's demand.
- **End-of-day inventory:** start-of-day inventory (previous end-of-day inventory plus any receipts at the start of the day) minus demand met, never below 0. With no receipts, this is `opening − demand × day`, floored at 0.
- **Unmet demand** is reported per day and is not carried forward or backfilled by later receipts.
- **Safety-stock breach day:** the first day whose end-of-day inventory is *strictly below* safety stock.
- **Stock-out day:** the first day whose demand cannot be fully met.
- **Days of cover:** `floor(opening / daily_demand)`, from on-hand inventory only. Scheduled receipts are not included. `null` (unbounded) when demand is 0.
- **Last fully covered day:** stock-out day − 1. If there is no stock-out in the horizon, it is the last horizon day. If the stock-out is on Day 1, or the horizon is empty, it is `null`.
- **Zero versus null:**
  - Shortfall counts and required quantities are never `null`. They use `0` to mean "none unmet" or "none needed".
  - Day numbers are `null` when the event does not occur in the horizon.
  - Days of cover is `null` only when it is unbounded.
  - Minimum end-of-day inventory is `null` only when the horizon is empty.
  - A needed-by day is `null` whenever its quantity is `0`.
- Use integers for unit quantities. No floating-point rounding in inventory math.

### 3.2 Receipt-aware required quantities (spec §8.2)

Scheduled receipts are inbound quantities already planned besides the affected shipment, such as another open delivery or a supply option being evaluated.

- Only receipts on Days 1 to *A* − 1 count. Receipts on or after Day *A* fall outside the horizon and are ignored.
- Let `R(d)` be the total in-horizon scheduled receipts on Days 1 through *d*.
- For each horizon day *d*:
  - Stock-out deficit: `S(d) = demand × d − opening − R(d)`
  - Safety-stock deficit: `K(d) = demand × d + safety_stock − opening − R(d)`

| Quantity (single delivery) | Value | Needed by start of |
|----------------------------|-------|--------------------|
| Minimum extra units to avoid stock-out | `max(0, max S(d))` over the horizon | First day with `S(d) > 0`, which is the stock-out day |
| Minimum extra units to maintain safety stock | `max(0, max K(d))` over the horizon | First day with `K(d) > 0`, which is the earlier of the breach day and the stock-out day |

Rules:

- **Timing matters.** The maximum is taken day by day, not at the end of the horizon, so a receipt that arrives after a shortfall cannot hide it.
- **Empty horizon.** When *A* = 1, both quantities are `0` and both needed-by days are `null`. This holds even when opening is below safety stock and even when receipts are scheduled.
- **No receipts.** With no in-horizon receipts, both maxima fall on Day *A* − 1. The formulas then reduce to `max(0, demand × (A − 1) − opening)` and `max(0, demand × (A − 1) + safety_stock − opening)`.
- **Recovery Planner definitions.** A projection *prevents stock-out* when `S(d) ≤ 0` on every horizon day. It *maintains safety stock* when `K(d) ≤ 0` on every horizon day.

### 3.3 Rule IDs (spec §8.3)

Calculation traces cite these IDs, each with rule version `clock-v1` (owner decision C-08, 2026-10-31). They name the calculations above and change no formula. They are not the `EC-CLK-nn` edge-case IDs.

| Rule ID | Calculation |
|---------|-------------|
| `CLK-01` | Daily inventory projection and horizon roll-forward (Days 1 to *A* − 1; start-of-day receipts; receipts on or after Day *A* ignored) |
| `CLK-02` | Days of cover |
| `CLK-03` | Safety-stock breach day |
| `CLK-04` | Stock-out day |
| `CLK-05` | Last fully covered day |
| `CLK-06` | Uncovered days, total unmet demand, and minimum end-of-day inventory |
| `CLK-07` | Receipt-aware stock-out deficit `S(d)`, extra units to avoid stock-out, its needed-by day, and `prevents_stockout` |
| `CLK-08` | Receipt-aware safety-stock deficit `K(d)`, extra units to maintain safety stock, its needed-by day, and `maintains_safety_stock` |

---

## 4. Transit-Time and Cost Engine (spec §9)

The TTCE is deterministic and versioned (`ttce-time-v1`, `ttce-cost-v1`, and `ttce-quote-v1` for the quote rules TQ-01 to TQ-03). Its outputs are `derived` estimates that list their supporting inputs and bases. Rule IDs appear in calculation traces.

### 4.1 Transport modes and data (spec §4.5, §9.8)

- **Modes:** air, ocean, road, rail, and multimodal (e.g., sea–air). An alternative's mode is its route profile's `mode_class`.
- **Simulated by default, user-provided where supplied.** For all five modes, estimates use the simulated network dataset `sim-network-v1` by default. A user may supply quotes or data for a specific alternative, such as rates, travel times, or ambient overrides. Those values carry basis `user_provided`, or `verified_evidence` / `unverified_evidence` when linked to evidence (§8).
- **Nothing live in the MVP:** no live ETAs, no live prices, no live weather or climate feeds, and no live SAP integrations, for any mode.
- A mode with no route profile for the selected origin and destination is reported as `unavailable`, with a reason. It is never estimated from another mode.
- Simulated network values are illustrative and uncalibrated. Display labels may name real places, but values must be labelled "simulated".
- Spec §9.8 lists the integrations genuine live estimates would need. None are integrated.

### 4.2 Units

| Quantity | Representation |
|----------|----------------|
| Time | Integer hours. A window starting on Day *s* for *n* days covers hours `[(s − 1) × 24, (s − 1 + n) × 24)`. |
| Temperature | Integer °C. |
| Mass, quantities | Integer kg, pallets, containers, and inventory units. |
| Money | Integer minor units of one ISO 4217 currency per alternative. Rates are in minor units per charge unit; percentages are in basis points. |
| Rounding | Percentages use `round_half_up(base × bp / 10,000)`. Hour derivations use `ceil`. |
| Time zones | Not modelled. |

### 4.3 Transit-time rules (`ttce-time-v1`, spec §9.2)

Leg travel time is `travel_hours`, or **TT-00** `ceil(distance_km / planning_speed_kmh)`. If neither is available, transit is `unknown`.

Start at `t = (ready_day − 1) × 24`. For each leg, in order:

1. **TT-01, departure closure:** while `t` is inside a closure on the departure node or segment, set `t` to the window end. If a closure has unknown duration and has started by `t`, transit is `unknown`.
2. **TT-02, segment capacity:** add the hours from the segment's capacity-delay table. A `not_estimable` result makes transit `unknown`.
3. **TT-03, weather:** if a weather condition is active at `t` on the departure node or segment, add the table's hours for (leg mode, condition). If the table has no such entry, add nothing and record "not modelled".
4. **TT-04, travel:** add the leg's travel hours.
5. **TT-05, arrival closure:** same as TT-01, for the arrival node.
6. **TT-06, node capacity:** add the hours from the arrival node's capacity-delay table.
7. **TT-07, handling:** add the leg's `arrival_handling_hours`.

Then:

- **TT-08:** `T = t_end − (ready_day − 1) × 24`.
- **TT-09:** `A = ready_day + ceil(T / 24)`. This is consistent with start-of-day receipts.
- **TT-10, TCU usage hours:** the hours of every leg that uses a given temperature-control unit, summed. GDP-TRANSIT-01 uses this value.

Weather and capacity change transit **only** through TT-02, TT-03, and TT-06, with a matching table entry. Temperature and climate affect **compliance only**, never transit or cost.

### 4.4 Delay-table validation (exact behavior, spec FR-TTC-05)

| Input | Element's table | Behavior |
|-------|-----------------|----------|
| Capacity restriction | No capacity-delay table | **Invalid.** API returns HTTP 422. The workspace control is disabled with a reason. |
| Capacity restriction | Capacity-delay table exists | Accepted. TT-02 / TT-06 apply. A `not_estimable` threshold makes transit `unknown`. |
| Weather condition | No weather-delay table **at all** | **Invalid.** API returns HTTP 422. The workspace control is disabled with a reason (e.g., "No weather-delay table for PORT-D"). |
| Weather condition | Table exists, but no entry for a particular (mode, condition) | **Accepted.** The scenario runs, transit is unchanged for that effect, and the affected alternatives show "not modelled". The control stays enabled. |
| Weather condition | Table has an entry for (mode, condition) | Accepted. TT-03 adds the hours. |

### 4.5 Cost rules (`ttce-cost-v1`, spec §9.3 to §9.6)

- **TC-01, charge quantities:** `pallets = ceil(quantity / units_per_pallet)`, `gross_kg = pallets × gross_kg_per_pallet`, `containers = ceil(pallets / pallets_per_container)`, and one shipment.
- **TC-02, line amounts:** `rate × charge quantity`. Percentage items are `round_half_up(sum of referenced items × bp / 10,000)`.
- **TC-03, conditional items:** an item marked `when_disruption_active:<element>` applies only if a closure or capacity restriction on that element is active at the start of the leg it belongs to. This includes a closure of unknown duration that has already started.
- **TC-04, change fee:** each route profile carries one. It applies to every alternative except the current plan, so it moves when the current plan changes.
- **TC-05, total:** the sum of applicable items. The total is `unknown` if:
  - any applicable rate is unknown;
  - the shipment quantity or packaging is unknown; or
  - currencies are mixed within the alternative.
  
  Known items are still listed.
- **Always listed as "not modelled":** duties and tariffs, taxes, insurance, demurrage and detention, storage during waits, volumetric and minimum chargeable weight, and currency conversion.
- **Across alternatives:** costs are compared only when they share one currency. Otherwise, cost is treated as unknown for ranking, with a note. TRACE never converts currencies.
- **Estimate status:** `estimated`, `cost_unknown`, `transit_unknown`, `unavailable`, or `excluded`. Only candidates with a known arrival are ranked.
- **Quotes** (`ttce-quote-v1`; they change both cost and transit, so they carry their own version; owner decision V-1a, 2026-10-31):
  - **TQ-01:** a valid user-provided quote replaces modelled cost, and also transit if it includes transit hours. TT rules are then not applied to that alternative.
  - **TQ-02:** an expired quote is not used and is flagged.
  - **TQ-03:** a quote with unknown validity is used and listed as an uncertainty.

### 4.6 Declared limitations (spec §9.7)

The TTCE model:

- is not calibrated against real carrier performance;
- uses simulated tables and rate cards;
- checks departure-side weather only;
- checks closures and capacity at leg boundaries only;
- has no schedules, cut-offs, booking capacity, or time zones;
- excludes the cost items above.

Every dossier that uses the TTCE states these limitations.

---

## 5. Recovery Planner and ranking (spec §10.7)

- **Candidates come only from:**
  - TTCE transport alternatives, which change the affected shipment's route or mode and so replace *A*;
  - supply options from the user or the adapter: expedite, alternate supplier, or stock transfer. These are additional receipts evaluated against the current plan's *A*.
  
  Never invent candidates, quantities, costs, or arrival days. If the current plan's *A* is unknown, supply options are listed as not evaluable.
- **Ranking keys, in order:**
  1. `prevents_stockout` true first;
  2. `maintains_safety_stock` true first;
  3. lower total unmet demand before the affected shipment arrives;
  4. earlier arrival day;
  5. lower cost, with `unknown` cost ranking after every known cost;
  6. candidate ID ascending.
- Ranking happens before compliance filtering and never removes a candidate. Candidates with an unknown arrival are listed but not ranked.
- **Recommendation:** the highest-ranked compliant candidate, or `null` if none is compliant. The approver may choose any compliant candidate.
- **Candidate IDs** are unique and compared by Unicode code point, never by insertion order or locale collation (P-26; P-27 owner-confirmed 2026-10-31). Compliance never changes a rank.
- **Rule IDs** (spec §10.7; owner decision C-11, 2026-10-31). Calculation traces cite them, each with rule version `recovery-planner-v1`:

| Rule ID | Rule |
|---------|------|
| `REC-RANK-01` | `prevents_stockout` true first |
| `REC-RANK-02` | `maintains_safety_stock` true first |
| `REC-RANK-03` | Lower resulting total unmet demand before arrival |
| `REC-RANK-04` | Earlier arrival day |
| `REC-RANK-05` | Lower cost; `unknown` after every known cost |
| `REC-RANK-06` | Candidate ID ascending, by Unicode code point |
| `REC-RANK-07` | Rank assignment: evaluable candidates get 1-based ranks in the lexicographic order of `REC-RANK-01` to `REC-RANK-06`; candidates that cannot be evaluated get rank `null` (owner decision R-1, 2026-10-31) |
| `REC-SELECT-01` | Recommendation: the highest-ranked compliant candidate, or `null` if no ranked candidate is compliant |

---

## 6. Compliance Engine: `gdp_cold_chain_demo` v2 (spec §10.8)

Rule packs are versioned config, separate from analyzers, and selected deterministically. `regulatory_profile = gdp_cold_chain` selects `gdp_cold_chain_demo` **v2**, which has nine rules. An unsupported profile results in coverage unavailable.

| Rule ID | Check (transport alternatives) |
|---------|--------------------------------|
| `GDP-TEMP-01` | Every leg has a temperature-control unit (TCU) whose validated product range lies within 2–8 °C. |
| `GDP-TEMP-02` | No declared product-temperature excursion (shipment-level or on a leg) has `min_c ≤ 0`. |
| `GDP-TEMP-03` | Every TCU has continuous monitoring with records. |
| `GDP-TEMP-04` (**new in v2**) | Every leg's expected ambient range (season climate profile or user override) lies within its TCU's validated ambient range, **and** no declared product-temperature excursion is outside 2–8 °C. |
| `GDP-PARTNER-01` | Every carrier (or, for supply options, supplier and carrier) is qualified. |
| `GDP-PARTNER-02` | Every handling node (handling hours > 0), or receiving or transferring site, is GDP-authorized. |
| `GDP-TRANSIT-01` | Every TCU's usage hours (TT-10) are at or below its validated duration. Supply options use their declared transit attributes. |
| `GDP-STATUS-01` | Stock is released (not quarantined, rejected, or recalled). |
| `GDP-TRACE-01` | Batch or lot traceability is maintained end to end. |

Supply options are evaluated from their compliance attributes against the same nine rules.

Rules:

- Evaluate **all** rules for **every** candidate, in **every** run, and record every result.
- A candidate is compliant only if every applicable rule passes. Traces cite this aggregate rule as `CMP-AGG-01`, version `compliance_engine_version` (`compliance-engine-v1`), because it is the engine's rule, not a rule pack's (owner decisions G-1 and G-1v, 2026-10-31). GDP rule trace entries carry the pack's `rule_pack_version` and list the thresholds they applied as `config` inputs identified by `rule_set_version`; the two versions are distinct and both recorded (C-09, owner decision 2026-10-31).
- Missing data, including unknown TCU usage hours, is a **fail** with reason `insufficient_data`, never a pass.
- The rule-pack version is recorded in every run, dossier, and audit entry.
- The `gdp_cold_chain_demo` v2 thresholds are illustrative model assumptions, not verified regulatory requirements: traces list each threshold read as a `config` input (id `rule_set_version`, its path, the value read) with basis `assumption`, excluded from source propagation. This basis is approved for this pack only; it is not a convention for other packs (owner decision 2026-10-31).
- These rules are a hackathon demonstration aligned with the intent of the EU GDP guidelines. They are **not** validated regulatory logic. Any real deployment needs review by a qualified Responsible Person / QA. Say this in the README and UI.

---

## 7. Workspace, decisions, approval, and audit

### 7.1 Simulation Workspace (spec §6.6, §7.5, §10.9)

**Must (MVP)**

- **Workspace:** one per scenario, created on `DETECTED`, with an immutable baseline variant holding the confirmed inputs.
- **Variants:** what-if variants from the baseline or a copy, at most 10.
- **Automatic recalculation:** each accepted edit runs the full deterministic pipeline and creates a run. Runs on a variant execute one at a time, in order, and stale outputs are never shown as current.
- **Immutable runs:** each run stores the input snapshot with bases, all model, dataset, and rule-pack versions, outputs, the calculation trace, the dossier and `dossier_version`, and `changed_outputs` since the previous run. Runs are kept for audit and dossier binding. Fetching a single run (`GET /runs/{run_id}`) is Must.
- **Comparison:** 2–4 variants side by side, including against the baseline.
- **Reset-to-baseline:** produces outputs and a `dossier_version` identical to the baseline run's.
- **Edit validation:**
  - An invalid edit returns 422, leaving the variant and its current run unchanged.
  - An edit whose dossier fails validation is rolled back.
  - Required inputs cannot be set to `unknown` in the workspace. Event inputs, such as a closure duration, can.
- **No decorative controls:**
  - Every control declares the inputs it sets and its dependent outputs, and is enabled only if a model rule consumes it in the current scenario. Otherwise it is disabled with a reason, following the table rules in §4.4.
  - Tariff, duty, and exchange-rate controls are disabled and labelled ("Deferred: tariff analyzer not implemented", "Unsupported in MVP: currency conversion"). The API rejects values for them with 422.

**Should, not required for MVP acceptance**

- **Run replay:** re-execute a stored run from its snapshot and report "identical", or the differences with version differences. The original is never modified (FR-WS-08, FR-API-21, FR-UI-18, AC-40, EC-WS-05).

**Deferred**

- **Run-history navigation UI:** stepping through a variant's past runs (FR-WS-17, FR-UI-19).

### 7.2 Decision states (spec §7.8)

```
RECEIVED → NEEDS_CLARIFICATION → RECEIVED
RECEIVED → COVERAGE_UNAVAILABLE → RECEIVED
RECEIVED → DETECTED                    (type confirmed, one supported analyzer; workspace created)
DETECTED → ASSESSED → OPTIONS_GENERATED → COMPLIANCE_CHECKED → PENDING_APPROVAL
                                        (first valid run of the decision variant)
PENDING_APPROVAL → APPROVED → EXECUTED_SIMULATED
PENDING_APPROVAL → REJECTED
RECEIVED | NEEDS_CLARIFICATION | COVERAGE_UNAVAILABLE → WITHDRAWN
```

- Only these transitions are allowed. Anything else raises an error, changes nothing, and is audited.
- Terminal states: `REJECTED`, `EXECUTED_SIMULATED`, `WITHDRAWN`.
- `NEEDS_CLARIFICATION` and `COVERAGE_UNAVAILABLE` never carry runs, candidates, recommendations, or anything approvable.

### 7.3 Decision variant and dossier-bound approval (spec §7.7, §10.11, §10.12)

- **Decision variant:** exactly one per decision, initially the baseline. Changing it is audited and produces a new dossier version. Runs of other variants never change the decision's dossier.
- **Edits in `PENDING_APPROVAL`:** inputs of the decision variant may change during `PENDING_APPROVAL`. Each change creates a run and a new `dossier_version`. The decision's current dossier is the one from that variant's latest valid run.
- **Dossier version:** `dossier_version` is the SHA-256 hash of the canonical dossier JSON.
- **Approval conditions.** Approval succeeds only if all of these hold:
  - the caller has a demo session with the `approver` role;
  - the decision is in `PENDING_APPROVAL`;
  - the candidate belongs to the current dossier;
  - the request's `dossier_version` equals the current version (a stale version returns 409);
  - a fresh server-side compliance re-evaluation passes;
  - any required acknowledgement is present.
  
  Client-supplied "compliant" flags are ignored.
- **Lock:** after `APPROVED`, the decision variant is locked; edits return 409.
- Rejection requires an approver and a non-empty reason.
- Execution is **simulated** (`EXECUTED_SIMULATED`) and calls no external system.
- No auto-approval, timeout-approval, bulk-approval, or system-actor approval path exists. Of two concurrent approve or reject requests, exactly one succeeds.

### 7.4 Demo authentication (spec §10.17)

- **Accounts:** demo users and roles come only from environment variables (`TRACE_DEMO_USERS`, `TRACE_DEMO_PASSWORD_<USER_ID>`). No defaults are committed.
- **Sessions:** the server holds sessions in memory as opaque random tokens with an 8-hour expiry. The frontend keeps the Bearer token in memory only.
- **Role checks:** approve, reject, and execute verify the `approver` role from the server-side session, never from request content.
- **Fail closed:** if demo users or an approver are not configured, the corresponding actions are unavailable.
- It is labelled "Demo authentication — not production security" and is not production-grade.

### 7.5 Audit log (spec §10.13)

- Append-only. Entries are never edited or deleted through the application.
- **Every entry records:**
  - sequential ID, UTC timestamp, decision ID;
  - actor (component or session user ID);
  - action, previous state, new state;
  - input and output summaries;
  - rule-set version and analyzer ID and version;
  - `variant_id`, `run_id`, and `dossier_version` where relevant;
  - `source`.
- **Audited events:**
  - state transitions and refused transitions or edits;
  - clarifications, evidence additions and verifications, and routing decisions;
  - workspace edits, runs, resets, and decision-variant changes;
  - replays, once implemented;
  - dossier versions, approvals, rejections, and logins.
- **Fail closed:** if an audit write fails, the transition or run is not committed.
- LLM outputs are logged with `authoritative = false`.
- Secrets, passwords, and tokens are never logged.
- Start with a simple append-only JSONL file or SQLite table.

---

## 8. Provenance, evidence, and traces

### 8.1 Basis, source, and supporting inputs (spec §7.1)

Every fact, input value, estimate, and material dossier claim carries a `basis`:

| Basis | Meaning |
|-------|---------|
| `user_provided` | Entered or confirmed by an authenticated user, including user-entered quotes. |
| `verified_evidence` | Linked to at least one human-verified evidence record. |
| `unverified_evidence` | Linked only to evidence no human has verified yet. |
| `assumption` | Entered by a user with a mandatory rationale, or a documented `model_convention`. TRACE never creates any other kind of assumption. |
| `simulated` | From simulated fixtures or `sim-network-v1`. |
| `derived` | Computed by TRACE; carries `supporting_inputs` with their bases and the rule IDs used. |
| `unknown` | Not available. Shown as "Unknown", never estimated. |

- **`source`** is the originating system: `simulated`, `user_input`, `sap_hana_cloud`, `sap_genai_hub`, or `trace_workflow`. In the MVP, only `simulated`, `user_input`, and `trace_workflow` occur. `sap_genai_hub` appears only for LLM text, and only once that integration is verified and enabled.
- **Source assignment** (spec §7.1; C-10 decided 2026-10-31; D-E2 open):
  - *Direct source:* data entering TRACE keeps the source of the system it came from; a simulated fixture stays `simulated` whatever the intake path.
  - *Propagated source:* every derived value and every computed or assembled record, including `Scenario`, `Workspace`, and `Variant`, is `simulated` if any supporting input is `simulated`, `user_input` if all are `user_input`.
  - `supporting_inputs` lists every data value the applied rules read; configuration is excluded from propagation.
  - `trace_workflow` only on workflow-only records with no data lineage (template-only clarification questions, the decision record, pure state-transition audit entries); never on values, facts, estimates, claims, or trace entries. It never triggers the SIMULATED DATA badge.
  - Unknown from an evaluated input lists that input; unknown from absent information names what is missing. D-E2 is open: every inspected M2–M5 unknown reads at least one data input, but that is not yet a guarantee; revisit when the M8 analyzer exists. `propagate_source` fails closed on an empty set.
  - SAP source precedence and LLM-proposed facts stay open.
- **Basis summary:** derived outputs show which bases appear among their supporting inputs. Any output with a simulated supporting input is labelled SIMULATED ESTIMATE.
- **Unknown versus absent values (decision P-05, approved):** outputs use the `TracedValue` structure in `docs/AGENT_CONTRACTS.md` §1.3. An unknown value has `basis = "unknown"`, a `null` value, and a required reason, and is never estimated. A `null` with any other basis is allowed only where spec §8.1 or §9.5 permits it, and states its `null_meaning` (`does_not_occur`, `unbounded`, `empty_horizon`, `not_needed`, or `not_applicable`). This does not change any convention in §3.
- **Badge:** the UI shows a persistent **SIMULATED DATA** badge whenever displayed data is simulated.
- **Data access** goes through adapters called by the orchestrator. The simulated adapter is the default.

### 8.2 Evidence (spec §7.4, §10.2)

- **Required fields:** source type, source reference, at least one claim, and non-empty `limitations`. A locator (URL or document ID) is required where available; otherwise give a reason.
- **Unknown times:** publication, observation, and retrieval times stay `null` when unknown, are shown as "Unknown", and are never defaulted.
- **Immutability:** evidence records are immutable. Corrections create superseding records.
- **Verification:** a user marks a record `human_verified`, and this is audited. Simulated evidence can never be marked verified.
- **Effect on basis:** a fact's basis is computed from its linked evidence. Verifying evidence for a decision-variant input creates a new run and a new dossier version.
- **Origin:** evidence comes only from users and data adapters, never from TRACE or an LLM.

### 8.3 Calculation traces (spec §10.10)

- Every run stores a trace. For every output value, it records the formula or rule ID and version, the input references (fact, profile-parameter, quote, and evidence IDs) with their bases, and the intermediate values.
- The recommendation trace links: run → candidate evaluations → ranking-key values → compliance results → selection rule.
- A run fails validation if any output lacks a trace entry.
- Output references (`output_ref`, `changed_outputs`, `dependent_outputs`) and record paths are RFC 6901 JSON Pointers, e.g. `/alternatives/ALT-AIR/cost/total` (spec §7.1; P-07).
- **Run outputs and trace (owner decisions, 2026-10-31; `docs/AGENT_CONTRACTS.md` §8.3, §10.4):**
  - `Run.trace` is the only trace collection; engine results carry none.
  - A trace ID is `rt-` plus 32 hex digits of SHA-256 of its `output_ref`: unique within one run, identical across runs for the same output. Outside a run, a trace entry is addressed by (`run_id`, `trace_id`).
  - Collections whose membership depends on the inputs are keyed by the member's ID; fixed sequences are 0-based arrays. Presentation order is defined explicitly, never by JSON serialization.
  - Every run-output value is traced (its own entry), an alias (an exact copy of a traced value), a direct input echo (its input reference, no entry), an intermediate value of an entry, or a placeholder for a value never computed (it names its cause). Everything else is metadata.
  - Every rule ID has exactly one owner and version; one GDP rule pack per run.
  - A derived fact (FR-SEN-11) is a calculated value: traced by `SEN-DER-01`, owner the Scenario Interpreter, version `interpreter_derivation_version` (`sen-derivation-v1`), at `/derived_inputs/<input name>`. Claims read it through that entry, never by its fact ID (owner decision 2026-10-31).
- Each dossier material claim makes one atomic assertion of one of the spec §7.7 kinds (`number`, `date`, `time`, `quantity`, `cost`, `duration`, `compliance_result`, `external_event_statement`); with a value, its `basis`, `source`, and `supporting_inputs` equal the value's. Its references are the complete transitive closure of upstream trace entries and of fact, evidence, and quote IDs, sorted by code point; unresolved dependencies and cycles fail validation (spec §7.7; P-51 resolved 2026-10-31).
- The UI shows a "Why?" panel for any displayed number.

---

## 9. Golden values (spec §11)

Fixtures are simulated data, loaded through normal intake. No production code may reference their IDs, names, or values (ARCH-08, AC-20).

### 9.1 Insulin regression fixture (spec §11.1)

The insulin scenario is a **regression fixture only**, not a hardcoded application scenario. It is a `shipment_delay` with a direct arrival day and no route plan, so transport alternatives are "Not available".

| Field | Value |
|-------|-------|
| Product | Insulin (cold chain, 2–8 °C, must not freeze), `gdp_cold_chain` |
| Opening inventory | 4,200 units |
| Daily demand | 420 units/day |
| Safety stock | 840 units |
| Affected shipment arrival | Start of Day 12 |
| Scheduled receipts | None (explicitly empty) |

End-of-day projection with no recovery action:

| Day | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|-----|---|---|---|---|---|---|---|---|---|----|----|
| End inventory | 3,780 | 3,360 | 2,940 | 2,520 | 2,100 | 1,680 | 1,260 | 840 | 420 | 0 | 0 (420 unmet) |

Day 12 begins with the delayed shipment received, so Day 12 demand is served by that shipment.

| Metric | Expected value |
|--------|----------------|
| Days of cover | 10 |
| Day 8 end inventory | 840, equal to safety stock, **not** a breach |
| Safety-stock breach day | Day 9 |
| Last fully covered day | Day 10 |
| Stock-out day (first unmet demand) | Day 11 |
| Uncovered days before shipment | 1 (Day 11 only) |
| Unmet demand before shipment | 420 units |
| Minimum extra units to avoid stock-out | 420 units, available by start of Day 11 |
| Minimum extra units to stay at or above safety stock until arrival | 1,260 units, available by start of Day 9 |

Simulated supply options and expected results:

| Option | Type, quantity, arrival | Prevents / maintains | Rank | Compliant | Failing rules |
|--------|-------------------------|----------------------|------|-----------|---------------|
| OPT-B | Alternate supplier, 1,500, Day 7 | Yes / Yes | 1 | No | `GDP-PARTNER-01` only (of nine rules) |
| OPT-A | Stock transfer, 1,260, Day 8 | Yes / Yes | 2 | Yes | None |
| OPT-C | Expedite, 420, Day 11 | Yes / No (breach Day 9) | 3 | Yes | None |

**Recommended: OPT-A.** The unmet-demand ranking key leaves this ranking unchanged. The demand-500 what-if values are in spec §11.1.

### 9.2 Receipt-aware reference cases (spec §14.1)

| Case | Inputs | Avoid stock-out | Maintain safety stock |
|------|--------|-----------------|-----------------------|
| EC-CLK-13 | Insulin values plus 420 units at start of Day 10 | 0 (no stock-out; needed-by `null`) | 840 by start of Day 9 |
| EC-CLK-14 | Opening 4,200, demand 420, safety stock 840, arrival Day 15, 2,000 units at start of Day 12 | 420 by start of Day 11 | 1,260 by start of Day 9 |
| EC-CLK-15 | Insulin values plus 420 units at start of Day 12 (outside horizon, ignored) | 420 by start of Day 11 | 1,260 by start of Day 9 |
| EC-CLK-16 | Arrival Day 1, opening 800, demand 420, safety stock 840, 500 units on Day 1 | 0 | 0 |

A formula that ignored receipt timing would give wrong answers: 420 and 1,260 for EC-CLK-13, and 0 and 520 for EC-CLK-14.

### 9.3 Transport fixture TF-1, baseline variant V1 (spec §11.2)

TF-1 has 5,000 units (10 pallets, 2,500 kg, 1 container). Destination inventory: opening 6,000, demand 500/day, safety stock 1,000. The `SEG-RED-SEA` closure runs from Day 1 for 14 days. Currency is EUR, with amounts in cents. The current plan is `ALT-SUEZ`.

| Alternative | T (h) | *A* | Unmet before *A* | Cost (cents) | Rank | Compliant |
|-------------|-------|-----|------------------|--------------|------|-----------|
| `ALT-AIR` | 90 | 5 | 0 | 1,367,500 | 1 | Yes |
| `ALT-SEAAIR` | 430 | 19 | 3,000 | 1,060,000 | 2 | Yes |
| `ALT-RAIL` | 552 | 24 | 5,500 | 640,000 | 3 | Yes |
| `ALT-CAPE` | 864 | 37 | 12,000 | 516,000 | 4 | Yes |
| `ALT-SUEZ` (current) | 888 | 38 | 12,500 | 450,000 | 5 | Yes |
| Road | — | — | — | — | `unavailable` | — |

- **Recommended:** `ALT-AIR`.
- **Baseline impact (current plan, *A* = 38):** days of cover 12, breach Day 11, stock-out Day 13, unmet 12,500. Extra units: 12,500 by Day 13 to avoid stock-out; 13,500 by Day 11 to maintain safety stock.
- Variants V2–V14 in spec §11.2 are also golden values, including the 10-day re-rank, the storm that moves the recommendation to sea–air, the temperature failures, and unknown duration.

These values are the single source of truth. Code, tests, UI copy, README, and slides must agree with them. If any value changes, the change must be deliberate, explained in the PR, and made in both this file and the spec.

---

## 10. SAP integrations (spec §4.2, §9.8)

The MVP runs fully offline. In the default configuration (`TRACE_LLM_ENABLED=false`, simulated data adapter), TRACE makes no outbound network calls and needs no SAP credentials.

### 10.1 Current SAP status

| Item | Status |
|------|--------|
| SAP AI Launchpad playground chat | Tested successfully by hand, outside TRACE. Not an integration. |
| SAP Generative AI Hub service-key credentials for TRACE | Not verified |
| Application-level API calls from the TRACE backend | Not implemented, not verified |
| Network connectivity from the TRACE backend to SAP Generative AI Hub | Not verified |
| SAP HANA Cloud access | Not verified |
| SAP ERP integration | None; outside MVP scope |
| Live transport, rate, weather, or tariff data | None; not integrated (spec §9.8) |

### 10.2 SAP Generative AI Hub (optional)

- Controlled by `TRACE_LLM_ENABLED` (default `false`).
- **Verification first.** Do not enable it until all of these hold:
  - access is confirmed;
  - credentials are supplied through environment variables;
  - a standalone API connection check from the TRACE backend environment succeeds.
  
  A successful SAP AI Launchpad playground test does not count as verification.
- **Inputs:** only scenario text, structured records, or evidence text the user supplied. No secrets.
- **Outputs:** labelled non-authoritative, and passed through deterministic validators (FR-LLM-08).
- **Fallbacks:** on error, timeout, or the disabled flag, fall back to deterministic templates. Everything, including the workspace, must work with the LLM disabled.
- Tests must never call the live service. Mock the client.

### 10.3 SAP HANA Cloud (deferred)

Do **not** build the HANA adapter until all of these are true and noted in §14:

1. Access to an instance is confirmed.
2. Credentials are supplied through environment variables, and the connection works from a standalone check script.
3. Read access is verified against the actual schema we will use.

Then: read-only first, behind the same adapter interface, with integration tests marked `@pytest.mark.integration` and skipped by default when credentials are absent.

---

## 11. Tech stack and layout

- **Backend:** Python 3.11+, FastAPI, Pydantic models for all inputs and outputs.
- **Frontend:** React + TypeScript (Vite).
- **Tests:** pytest (backend). Add frontend tests only when there is logic worth testing.
- **Version control:** GitHub.

Proposed structure (create directories only when they get real content):

```
trace/
├── CLAUDE.md
├── README.md
├── docs/PRODUCT_SPEC.md
├── .env.example                 # variable names only, no values
├── .gitignore                   # must include .env
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app and routes
│   │   ├── models/              # Pydantic contracts (basis, source, supporting_inputs)
│   │   ├── interpreter/         # Scenario Interpreter (intake, clarification)
│   │   ├── evidence/            # Evidence Manager
│   │   ├── router/              # Analyzer registry + Analyzer Router
│   │   ├── analyzers/
│   │   │   └── transport_disruption/
│   │   ├── engines/
│   │   │   ├── ttce/            # transit-time and cost rules
│   │   │   └── stockout/        # Stock-out Clock
│   │   ├── recovery/            # Recovery Planner
│   │   ├── compliance/          # framework + rule_packs/gdp_cold_chain_demo_v2
│   │   ├── workspace/           # variants, runs, comparison, reset
│   │   ├── traces/
│   │   ├── dossier/             # builder + validator
│   │   ├── orchestrator/        # state machine, approval, audit
│   │   ├── auth/                # demo authentication
│   │   ├── llm/                 # optional assistance + validators + templates
│   │   ├── adapters/            # simulated (default), hana (later)
│   │   └── data/simulated/      # sim-network-v1, simulated master data
│   └── tests/
│       └── fixtures/            # insulin regression fixture, TF-1 scenario inputs
└── frontend/
    └── src/
```

---

## 12. Build order

Work through these in order. Do not start a step until the previous one's tests pass. Requirement and test IDs refer to the spec.

1. **Skeleton.** `.gitignore`, `.env.example`, pytest running, and the core Pydantic contracts (`basis`, `source`, `supporting_inputs`, units).
2. **Stock-out Clock.** Insulin golden values (§9.1), receipt-aware cases, and all of spec §14.1 (EC-CLK-01 to EC-CLK-16).
3. **TTCE.** Rules TT-00 to TT-10, TC-01 to TC-05, and TQ-01 to TQ-03. Delay-table validation exactly as in §4.4. TF-1 transit, arrival, and cost values for V1 and the variants. Spec §14.2.
4. **Recovery Planner.** Candidates from TTCE alternatives and supply options, and the ranking keys in §5. Insulin ranking B, A, C; TF-1 rankings and re-ranks.
5. **Compliance Engine and `gdp_cold_chain_demo` v2.** One passing and one failing test per rule, including `GDP-TEMP-04` and `GDP-TRANSIT-01` with TCU usage. `insufficient_data` cases.
6. **Scenario Interpreter, Evidence Manager, and Analyzer Router.** Runtime intake, keyword suggestion, clarification loop, evidence rules, coverage report for unsupported types. Spec §14.4 to §14.6.
7. **Calculation traces, Dossier Builder, and Validator.** Every number traceable, and a dossier that passes validation. Spec §14.8.
8. **Simulation Workspace.** Variants, immutable runs, automatic recalculation, `changed_outputs`, comparison including against the baseline, reset-to-baseline, and the control catalog with no decorative controls. Spec §14.3, except the Should-level EC-WS-05.
9. **Decision Orchestrator.** Extended state machine, decision variant, dossier-version-bound approval, audit log, demo authentication. Tests must prove that:
   - invalid transitions fail;
   - non-compliant candidates cannot be approved;
   - stale dossier versions are refused;
   - execution without approval fails;
   - every step writes an audit entry.
   
   Spec §14.9 and §14.11.
10. **FastAPI endpoints** for the full pipeline, with API tests. Spec §15.1 to §15.5.
11. **React frontend:** workspace as the primary screen, alternatives table, inventory chart, "Why?" panel, dossier with basis labels, approval, audit view, SIMULATED badges, and disabled-with-reason controls.
12. **Should items:** run replay and run list (FR-WS-08, FR-API-21, FR-UI-18, AC-40), and the dossier comparison appendix (FR-WS-16).
13. **Optional LLM assistance** with mocked tests and fallbacks. Live calls only after the §10.2 verification conditions are met.
14. **HANA adapter**, only after the §10.3 conditions are met.

**Deferred, do not build in the MVP:**

- run-history navigation (FR-WS-17, FR-UI-19);
- the `tariff_change`, `supplier_outage`, and `demand_shock` analyzers;
- live data integrations;
- currency conversion;
- combined actions.

---

## 13. Working conventions

### Commands (update once they actually exist and work)

```bash
# Backend
cd backend && pip install -r requirements.txt
cd backend && pytest
cd backend && uvicorn app.main:app --reload

# Frontend
cd frontend && npm install
cd frontend && npm run dev
cd frontend && npx vitest run
```

### Testing

- Every component has unit tests. Core logic aims for full branch coverage. Every Must requirement has a test that references its ID.
- Golden values (§9 and spec §11) are tests, not comments.
- **Safety tests are required:**
  - compliance cannot be skipped;
  - approval cannot be forged, skipped, or made against a stale dossier version;
  - the LLM path cannot change any decision field;
  - unsupported controls are rejected.
- **Sensitivity tests are required:** changing a supported input must change its dependent outputs where the model says it should (spec §15.3), and must not change them where it says it should not.
- Run the full test suite before every commit that touches backend logic.

### Git

- Small, focused commits with clear messages (e.g., `ttce: add TT-01 closure wait and TF-1 V2 test`).
- Feature branches and pull requests into `main`. `main` should always pass tests.
- Never commit `.env`, service keys, or credential files. If a secret is committed by mistake, stop, report it, and rotate it. Removing it from history is not enough.

### Code style

- Type hints everywhere. Pydantic for boundaries.
- Pure functions for calculations and rules, with no I/O inside them.
- No scenario-, fixture-, or network-element-specific logic in production code.
- Clear names over clever code. No premature abstraction.

### Reporting progress

When summarizing work, state: what changed, which tests were added, the exact test command run, and the result. List anything that is stubbed, simulated, or not yet tested.

### Spec section references

| Topic | Spec section |
|-------|--------------|
| Analyzer coverage, mode data coverage | §4.4, §4.5 |
| Pipeline, components, analyzer contract, routing, recalculation | §6.1 to §6.6 |
| Basis labels, evidence, workspace runs, network data, dossier, states | §7.1 to §7.8 |
| Inventory conventions, receipt-aware quantities | §8, §8.2 |
| TTCE rules, costs, quotes, limitations, live-data needs | §9.1 to §9.8 |
| Functional requirements (demo authentication is §10.17) | §10 |
| Fixtures (insulin, TF-1) | §11.1, §11.2 |
| Edge cases (Stock-out Clock §14.1, TTCE §14.2) | §14 |
| Acceptance criteria (Should-level in §15.6) | §15 |

---

## 14. Current status

Update this section only after the relevant tests pass.

**MVP (Must)**

- [x] Repo skeleton, test harness, core contracts
- [x] Stock-out Clock
- [x] Transit-Time and Cost Engine
- [x] Recovery Planner
- [x] Compliance Engine and `gdp_cold_chain_demo` v2
- [x] Scenario Interpreter
- [x] Evidence Manager
- [x] Analyzer Router
- [x] Calculation traces
- [x] Dossier Builder and Validator
- [x] Simulation Workspace (variants, runs, recalculation, comparison, reset)
- [x] Decision Orchestrator (state machine, decision variant, approval, audit)
- [x] Demo authentication
- [x] API endpoints
- [x] Frontend

**Should**

- [ ] Run replay and run list

**Deferred**

- [ ] Run-history navigation UI

**SAP**

- [x] SAP AI Launchpad playground chat tested manually (outside TRACE; not an integration)
- [ ] SAP Generative AI Hub application-level API access verified (credentials and connectivity from the TRACE backend)
- [ ] LLM assistance (optional)
- [ ] SAP HANA Cloud access verified
- [ ] SAP HANA Cloud adapter

**Implemented and tested so far (2026-11-01):** build-order steps 1 to 10, the backend MVP: every component, the Decision Orchestrator with approval and audit, demo authentication, and the FastAPI endpoints (2,891 tests, `-W error`). Not built: the frontend (step 11), the Should items (step 12), optional LLM assistance (step 13), the HANA adapter (step 14).
**Analyzers implemented:** `transport_disruption`. `tariff_change`, `supplier_outage`, and `demand_shock` are unsupported.
**Transport estimates:** produced by the TTCE from the simulated dataset `sim-network-v1`, or user-provided quotes and overrides where supplied. No live ETAs, prices, or weather feeds.
**Live SAP integrations:** none. Default data and all execution are simulated; user-entered data is labelled user-provided.
**SAP AI access:** SAP AI Launchpad playground chat tested manually. Application-level API integration, credentials, and connectivity from TRACE are unverified. `TRACE_LLM_ENABLED` stays `false`.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- When graphify-out/graph.json exists, run `graphify query "<question>"` before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Read raw files only for lines the graph or an earlier read already located. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.
