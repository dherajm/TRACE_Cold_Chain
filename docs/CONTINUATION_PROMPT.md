# Continuation prompt: TRACE, M7 closeout (written 2026-10-31)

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
- Do not reopen approved decisions: P-05, P-06, P-07, P-40, P-51, C-01, C-08, C-09, C-10 (except D-E2), C-11, T-1, TID-1, the claim-ID scheme, SEN-DER-01, and P-27. Keep P-50 deferred.
- Report exactly what changed, which tests were added, the exact commands run, and the results. Never mark a milestone complete unless all of its tests pass. **M7 is not complete.**
- After code changes, run `graphify update .` (AST only). Run the full suite under `-W error` before any commit that touches backend logic.

## Environment

- Python 3.11 with Pydantic v2. From the repository root:
  - `python3.11 -m venv .venv`
  - `.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt`
- Tests, from `backend/`: `../.venv/bin/pytest -W error -q -p no:cacheprovider`. Expected at handoff: **2,559 passed**.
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

**Still blocked (keep these restrictions until the owner decides):**

- Supply options: P-25 / C-05. SUP-1 rejects supply-option candidates.
- No-shipment cost (`TtceOutputBlocked`) and the no-candidate Planner result (`PlannerOutputBlocked`): D-E2, fail-closed.
- Section 10 audit history: no `AuditEntry` model yet.
- C-02: the run-to-dossier cardinality.

## Your next task: M7 closeout

The owner has paused M8. **Do not start M8 batch 8B or any other M8 feature.**

The owner received the closeout review below and has **not yet answered**. Start by asking which of D1–D6 they approve (one question). Implement only what they approve, one item at a time, each with its tests.

### Decisions awaiting the owner (recommended choices)

**D1. P-25 / C-05 supply-option compliance contract.** One `SupplyOptionCompliance` record per option, containing:

- `supplier {supplier_id, qualified}` and `carrier {carrier_id, qualified}`;
- `source_site {site_id, gdp_authorized}` (stock transfer only) and `receiving_site {site_id, gdp_authorized}`;
- one `tcu {tcu_id, product_min_c, product_max_c, ambient_min_c, ambient_max_c, validated_duration_hours, monitoring}`;
- `expected_ambient_min_c` and `expected_ambient_max_c`;
- `declared_tcu_usage_hours`;
- `excursions`, `released`, and `batch_traceable`.

How it works:

- **Rule coverage:** TEMP-01, 03, 04 and TRANSIT-01 read the TCU; TEMP-02 and 04 read the excursions; PARTNER-01 reads the carrier and supplier; PARTNER-02 reads the sites; STATUS-01 reads `released`; TRACE-01 reads `batch_traceable`.
- **Missing values:** any attribute may be `null`, and its rule then fails with `insufficient_data`.
- **One movement only** (a single TCU and carrier). Multi-leg supply moves are declared as not modelled.
- **Qualification** comes from a record flag, as C-03 already does for carriers.
- **No new reference kind:** a user-entered option is one `fact` per option, and an adapter option is a `profile_parameter`. Values are addressed by JSON Pointer paths into that one record, the same pattern as the TTCE records in 7B-4. `ClaimReferences`, D-F and P-51 are unchanged.
- **Implementation:** the nine rule functions need only an adapter view of a supply option, not new logic.

**D2. Applicability.**

- A supplier is required for `alternate_supplier` and `expedite` options.
- For `stock_transfer`, the transferring site is checked under PARTNER-02, and PARTNER-01 checks the carrier only.
- All nine rules still apply (P-30).

**D3. D-E2 for no-shipment cost.**

- `shipment_quantity` and `packaging_profile` become required whenever a route plan is given; "unknown" is allowed as an answer.
- Unknown cost then cites that fact as its input, so no new provenance rule is needed.

**D4. D-E2 for no-candidate Planner results.**

- The supply-option list becomes an explicit input, where an empty list is itself a fact.
- `REC-SELECT-01`'s `null` recommendation and the empty `PlannerResult` cite that list.
- With no candidates, `cost_comparability` is a plain `null` with no trace entry, because no ranking was applied.
- This makes AC-19 and EC-REC-01 buildable (no candidates, `recommended = null`, and a valid dossier).

**D5. C-02.**

- Every run builds and validates a dossier (`Run.dossier` required), because FR-WS-06, FR-WS-07, FR-WS-14, AC-39 and AC-41 need dossiers for non-decision variants.
- Only the decision variant's latest valid run is the decision's dossier and is approvable (FR-WS-10).
- This needs a one-sentence amendment to spec §7.7 to match FR-DOS-01 ("in every run").

**D6. Section 10 without M9.**

- Add an `AuditEntry` model exactly as in contracts §11.7, and `DossierRequest.audit_history: list[AuditEntry] | None`.
- Section 10 is put together when the dossier is read, through a `with_audit_history(dossier, entries)` helper, rather than frozen when the run is built.
- Rows show: audit ID, timestamp, actor, action, previous and new state, variant, run, dossier version, and source. Section 10 has no claims.
- Validation: every entry has the decision's ID, and entries are in strictly increasing `audit_id` order.
- `dossier_version` never changes (section 10 is already outside the hash). The P-44 action vocabulary does not block this.

### M7 acceptance gaps and how each will be tested

| Item | Gap | Test |
|---|---|---|
| AC-03, AC-02 contract path, insulin part of AC-23 | D1, D2 | Insulin options through the contract path: OPT-B fails only GDP-PARTNER-01, nine results each; the insulin dossier validates with OPT-A recommended (spec §11.1 values) |
| AC-19, EC-REC-01 | D4 | AC-19 inputs give a valid dossier with `recommended = null` and the AC-19 golden values |
| EC-DOS-04 | Section 4 has no "cost: Not available, with reason" (needs no decision; can be fixed now) | Every alternative `cost_unknown` (an unknown rate) gives a section 4 cost of "Not available" with a reason |
| No-shipment cost | D3 | Route plan with shipment "unknown" gives `cost_unknown` citing the fact |
| Section 10 | D6 | Ordered entries are shown; a wrong decision ID or order fails validation; the version doesn't change |
| AC-15 | Not tested byte-for-byte | Two identical runs give identical canonical bytes for outputs, trace, and dossier |
| AC-43 | No test cites it (the closure tests cover it) | Walk the V1 recommendation's closure: every ranking key, rule result, TT/TC rule, and input, with bases |
| EC-DOS-01, EC-DOS-02, AC-34, AC-11 | Behaviour is tested but the IDs aren't cited | Add the ID references (AC-14 requires them) |
| EC-DOS-03, the PENDING_APPROVAL part of AC-23, AC-04 | Need the state machine and approval | M9, out of M7 scope |

M7 closes when D1–D6 are decided and implemented, every non-M9 row above has passing tests that cite their IDs, and the full suite passes.

### Later work, not now

- M8 batches 8B to 8E and the run record (see the TD §16 M8 table).
- 8C needs P-31 and P-33.
- 8E needs an owner decision on `changed_outputs` semantics: AC-29 names "the ranking" and "the dossier", which are not `RunOutputs` positions, and doesn't say whether provenance-only differences count.
