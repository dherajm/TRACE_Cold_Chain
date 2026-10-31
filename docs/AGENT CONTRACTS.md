# TRACE Agent Contracts

| Field | Value |
|-------|-------|
| Document | Typed component contracts (Development Step 8) |
| Status | Draft for review. **No application code exists.** These contracts describe interfaces to be implemented with Pydantic. Nothing here is implemented. |
| Inputs | `CLAUDE.md`, `docs/PRODUCT_SPEC.md` ("spec"), `docs/ARCHITECTURE.md` ("architecture"), read in full |
| Authority | `CLAUDE.md` governs engineering rules, calculation conventions, ranking rules, and golden values. The spec governs requirements, data models, and API capabilities. The architecture governs component boundaries. If this document disagrees with any of them, the source wins and this document must be corrected. |

---

## 0. How to read this document

### 0.1 Status markers

| Marker | Meaning |
|--------|---------|
| *(none)* | The field, rule, or behavior is stated in a source document. The source is cited. |
| **†** | **Recommended identifier.** The spec names the concept in prose (e.g., "provider name") but gives no identifier. The snake_case name shown is a proposal, not an approved contract. |
| **Pending Specification (P-nn)** | The source documents do not define this. Listed in §13 with what is missing and, where necessary, a recommendation. |
| **Source conflict (C-nn)** | The source documents disagree. Listed in §14. Not resolved here. |
| **Approved** | A Pending Specification item or Source conflict that the project owner has decided. It keeps its ID in the register and is marked approved. |

### 0.2 Notation

- Types use Python and Pydantic notation: `int`, `str`, `bool`, `list[T]`, `T | None`, `Literal[...]`.
- **Required** means the field must be present. **Optional** means it may be absent. A field typed `T | None` that is required must be present, but may be `null` where the spec allows it.
- Component and function names are **illustrative**. The spec says interface names may change during implementation (spec §6.4).
- "Contract violation" means a caller broke a precondition that the orchestrator guarantees, such as passing unvalidated input to an engine. It is a programming error. The orchestrator fails closed: nothing is committed, and the failure is audited (NFR-04, FR-RTE-09).

### 0.3 Interaction rules (all contracts)

These come from architecture §5.2 and spec §6.2.

1. Components communicate only through the Decision Orchestrator.
2. The TTCE and the Stock-out Clock are pure functions: no persistence, no I/O, no clock reads, no randomness (FR-CLK-09, FR-TTC-01, FR-TTC-02, NFR-02).
3. The `transport_disruption` analyzer may compose the TTCE, the Stock-out Clock, and the Recovery Planner as pure library calls (architecture ADR-04, Recommended).
4. Compliance evaluation and dossier generation are separate components, called by the orchestrator. Analyzers never call them.
5. Only the Decision Orchestrator persists application data or calls adapters (FR-ORC-11).
6. No LLM output controls any quantitative calculation, ranking, compliance decision, routing, basis label, evidence status, approval, or execution (FR-LLM-03, FR-LLM-09).
7. Every input and output crosses a component boundary as a validated Pydantic model (spec §6.2).

---

## 1. Common types

These shared types are used by every contract. They belong in `backend/app/models/` (`CLAUDE.md` §11).

### 1.1 Enumerations

| Type | Values | Source |
|------|--------|--------|
| `Basis` | `user_provided`, `verified_evidence`, `unverified_evidence`, `assumption`, `simulated`, `derived`, `unknown` | Spec §7.1 |
| `Source` | `simulated`, `user_input`, `sap_hana_cloud`, `sap_genai_hub`, `trace_workflow` (workflow-only records with no data lineage; owner decision 2026-10-31) | Spec §7.1; `CLAUDE.md` §8.1 |
| `AssumptionKind` † | `user`, `model_convention` | Spec §7.1 ("marked `model_convention`") |
| `DecisionState` | `RECEIVED`, `NEEDS_CLARIFICATION`, `COVERAGE_UNAVAILABLE`, `DETECTED`, `ASSESSED`, `OPTIONS_GENERATED`, `COMPLIANCE_CHECKED`, `PENDING_APPROVAL`, `APPROVED`, `REJECTED`, `EXECUTED_SIMULATED`, `WITHDRAWN` | Spec §7.8 |
| `ScenarioType` | `transport_disruption`, `tariff_change`, `supplier_outage`, `demand_shock`, `other` | Spec §4.4 |
| `ScenarioSubtype` | `route_disruption`, `port_disruption`, `shipment_delay` | Spec §4.4, FR-TRN-01 |
| `TypeStatus` | `declared`, `suggested`, `confirmed`, `unknown` | Spec §7.3 |
| `ExtractionMethod` | `structured_input`, `clarification_answer`, `workspace_edit`, `key_value_parse`, `llm_proposed`, `adapter`, `derived` | Spec §7.3 |
| `Confirmation` | `confirmed`, `proposed` | Spec §7.3 |
| `CoverageResult` | `supported`, `needs_input`, `not_applicable` | Spec §6.4 |
| `EvidenceSourceType` | `official_notice`, `carrier_advisory`, `carrier_quote`, `news_article`, `internal_document`, `user_upload`, `simulated_fixture`, `sap_system` (future) | Spec §7.4 |
| `VerificationStatus` | `unverified`, `human_verified`, `simulated` | Spec §7.4 |
| `RegulatoryProfile` | `gdp_cold_chain` (M); `none_declared` (S, FR-CMP-04) | Spec §10.4 |
| `ModeClass` | `air`, `ocean`, `road`, `rail`, `multimodal` | Spec §7.6 |
| `LegMode` | `air`, `ocean`, `road`, `rail` | Spec §7.6 (legs have a single `mode`). Whether a leg may itself be `multimodal` is not stated: **P-01**. |
| `NodeType` | `site`, `port`, `airport`, `rail_terminal`, `hub` | Spec §7.6 |
| `TcuType` | `active`, `passive` | Spec §7.6 |
| `DisruptionKind` | `closure`, `capacity_restriction` | Spec §7.6 |
| `ChargeBasis` | `per_kg`, `per_pallet`, `per_container`, `per_shipment`, `pct_of` | Spec §7.6, TC-02 |
| `CostCategory` † | `freight`, `surcharge`, `handling_and_transshipment`, `temperature_control`, `pre_and_on_carriage`, `change_fee` | Spec §9.3 lists the categories in prose; identifiers are † |
| `EstimateStatus` | `estimated`, `cost_unknown`, `transit_unknown`, `unavailable`, `excluded` | Spec §9.5 |
| `OptionType` | `expedite`, `alternate_supplier`, `stock_transfer` | FR-REC-01 |
| `CandidateKind` † | `transport_alternative`, `supply_option` | FR-REC-01 (two candidate sources) |
| `Role` | `planner`, `approver` | FR-AUTH-02 |
| `ClaimKind` | `number`, `date`, `time`, `quantity`, `cost`, `duration`, `compliance_result`, `external_event_statement` | Spec §7.7 (P-40, owner-directed 2026-10-31) |
| `Season` | Values come from the dataset's climate profiles. Only `spring_autumn` appears in the spec (TF-1). The full value set is **P-02**. | Spec §7.6, §11.2 |
| `WeatherConditionCode` | Values come from each element's weather-delay table. Examples: `storm_warning`, `severe_storm`. The full value set is **P-02**. | Spec §7.6 |

### 1.2 Units and primitive types

These follow spec §9.1 and `CLAUDE.md` §3 and §4.2. No floating-point values are used for quantities, money, time, or temperature.

| Type | Representation | Constraints |
|------|----------------|-------------|
| `Day` | `int` | ≥ 1. Day 1 is the analysis start (spec §8). |
| `Hours` | `int` | ≥ 0. Hours are relative to the start of Day 1. A window starting on Day *s* for *n* days covers `[(s − 1) × 24, (s − 1 + n) × 24)`. |
| `InventoryUnits` | `int` | ≥ 0. Inventory units (e.g., packs or pens), never IU or SKUs. |
| `Kg` | `int` | ≥ 0 |
| `TemperatureC` | `int` | Integer °C |
| `BasisPoints` | `int` | ≥ 0 |
| `CapacityPct` | `int` | Range not specified. **P-03** (recommended: 0 to 100 inclusive). |
| `CurrencyCode` | `str` | ISO 4217 code. Validating against the full ISO list versus a three-letter uppercase pattern is **P-04**. |
| `Money` | `{amount_minor: int, currency: CurrencyCode}` | Integer minor units (spec §9.1). |
| `Id` | `str` | Opaque, server-generated, never derived from content (architecture ADR-25, Recommended). Used for every record ID **except** `scenario_id`, `decision_id`, trace IDs, and claim IDs. |
| `TraceId` | `str` matching `^rt-[0-9a-f]{32}$` | A trace entry's ID: `rt-` plus the first 32 hex digits of SHA-256 of its UTF-8 `output_ref` (`trace_id_for`). Deliberately derived from content (T-1, TID-1; owner decisions 2026-10-31; an ADR-25 exception): unique within one run's trace and identical across runs for the same output, so claims that reference it hash reproducibly (ADR-09B, AC-39). Outside a run, an entry is addressed by (`run_id`, `trace_id`). |
| `Key` | `str`, non-empty | Key of a keyed run-output collection; equals the member's own ID (L-1, owner decisions 2026-10-31). |
| `ClientScenarioKey` † | `str` | **Client-supplied**, not server-generated. It is the `scenario_id` idempotency key (spec §7.2, FR-SEN-14). Because scenario and decision share one ID (spec §7.8), the same value is the `decision_id`. Uniqueness is enforced by the orchestrator: the same key with different content returns `IDEMPOTENCY_CONFLICT` (409). Format, length, and character-set constraints are **P-46**. |
| `JsonPointer` | `str` | RFC 6901 JSON Pointer (P-07, owner decision 2026-10-31): starts with `/`; `~` only as `~0` or `~1`; the root pointer `""` is not used. Array positions are 0-based; P-19's 1-based `leg_index` is a field value. Helpers `json_pointer(*tokens)` and `parse_json_pointer(p)` escape and unescape. |
| `UtcTimestamp` | ISO 8601 UTC string | Injected by the orchestrator. Never read by pure components (NFR-02). |

### 1.3 Representing values, unknowns, and permitted nulls

The spec uses three distinct ideas that contracts must keep apart:

1. **A known value.**
2. **A `null` that the spec permits for a specific field** (spec §8.1). The spec gives `null` four different meanings, which must not be conflated:
   - an event that **does not occur** in a non-empty horizon (breach day, stock-out day, a last fully covered day when the stock-out is on Day 1);
   - **unbounded** days of cover (daily demand is 0);
   - an **empty horizon** (*A* = 1): minimum end-of-day inventory, and every horizon-dependent day metric;
   - **not needed**: a needed-by day whose required quantity is 0.
3. **An unknown value.** It is never estimated and is shown as "Unknown" (spec §7.1, `CLAUDE.md` §1 rule 5).

Because every output carries a `basis` (ARCH-05, NFR-07), the contracts use the basis to tell (2) and (3) apart, and a `null_meaning` field to tell the four kinds of (2) apart. This envelope structure is **approved by the project owner (P-05)** and recorded in spec §7.1 and `CLAUDE.md` §8.1.

**`TracedValue[T]`** (for outputs):

| Field | Type | Required | Rule |
|-------|------|----------|------|
| `value` | `T \| None` | Yes | When `basis = "unknown"`, `value` must be `null`. Otherwise `null` is allowed only for the fields and meanings in the table below. |
| `null_meaning` † | `Literal["does_not_occur", "unbounded", "empty_horizon", "not_needed", "not_applicable"] \| None` | Yes | Required if and only if `value` is `null` and `basis` is not `unknown`. Must be a meaning permitted for that field below. |
| `unit` | `str \| None` | Yes | Unit string for the value, e.g., `"inventory_units"`, `"hours"`, `"day"`, from the P-06 vocabulary (owner-approved; §13). |
| `basis` | `Basis` | Yes | |
| `source` | `Source` | Yes | Direct or propagated (§1.6). Never `trace_workflow`: a value always has data lineage. |
| `supporting_inputs` | `list[SupportingInput]` | Yes | Must be non-empty when `basis = "derived"` (spec §7.1). Whether an unknown value may have none is D-E2 (open). |
| `basis_summary` | `dict[Basis, int]` | Yes when `basis = "derived"` | Counts of bases among the supporting inputs (spec §7.1). |
| `trace_id` | `TraceId \| None` | Yes for traced outputs and aliases | Must resolve to a trace entry of the same run (FR-TRC-04): the entry whose `output_ref` is this value's position, or, for an alias, its target's (§8.3). `null` for a direct input echo or a placeholder. |
| `unknown_reason` | `str \| None` | Yes | Required and non-empty if and only if `basis = "unknown"` (FR-TTC-04, FR-DOS-03). |

**Permitted `null` meanings.** Any other `null` with a non-`unknown` basis is a contract violation.

| Field | Permitted `null_meaning` | Source |
|-------|--------------------------|--------|
| `days_of_cover` | `unbounded` (daily demand is 0). Never `empty_horizon`: days of cover is independent of the horizon. | Spec §8, §8.1 |
| `breach_day`, `stockout_day` (and the `resulting_` versions in §6) | `does_not_occur` (no event in a non-empty horizon); `empty_horizon` (*A* = 1) | Spec §8.1 |
| `last_fully_covered_day` | `does_not_occur` (stock-out on Day 1); `empty_horizon` (*A* = 1) | Spec §8.1 |
| `min_end_of_day_inventory` | `empty_horizon` only | Spec §8.1 |
| `needed_by_day` (both extra quantities) | `not_needed` (quantity is 0 in a non-empty horizon); `empty_horizon` (*A* = 1, where both quantities are 0) | Spec §8.1, §8.2 |
| TTCE values of an alternative whose status is `unavailable` or `excluded`, and that alternative's candidate-evaluation values (§6) | `not_applicable` † (no estimate is computed; the reason is in `status_reason` or `not_ranked_reason`) | Spec §9.5, FR-REC-05 |
| `CostLine.amount` of a line with `applied = false` | `not_applicable` † (the line is not charged; the reason is in `not_applied_reason`) | TC-03, TC-04; S-1, owner decisions 2026-10-31 |
| Shortfall counts and required quantities (`uncovered_days`, `total_unmet_demand`, both extra quantities) | **None.** Never `null`; `0` means none. | Spec §8.1, FR-CLK-08 |

When the horizon is empty, `empty_horizon` is used for every field that permits it (part of the approved P-05 structure).

**`InputValue[T]`** (for inputs to pure components):

| Field | Type | Required | Rule |
|-------|------|----------|------|
| `value` | `T \| Literal["unknown"]` | Yes | The literal `"unknown"` is allowed only where the spec permits an unknown input, e.g., a closure's `duration_days`, a cost `rate`, or a `change_fee` (spec §7.6). Required inputs can never be `"unknown"` when they reach an engine. |
| `basis` | `Basis` | Yes | |
| `source` | `Source` | Yes | Direct or propagated (§1.6). Never `trace_workflow`. |
| `ref` | `InputRef` | Yes | Where the value came from, so it can appear in `supporting_inputs`. |
| `supporting_inputs` | `list[SupportingInput]` | Yes; may be empty | Required non-empty when `basis = "derived"`. Spec §7.1 says every input value carries a basis, and a derived value "carries `supporting_inputs`: the input values with their bases, plus formula or rule IDs". `ref` identifies only where this value came from. It does **not** satisfy this requirement. |
| `assumption_kind` | `AssumptionKind \| None` | Yes | Required when `basis = "assumption"`. |
| `rationale` | `str \| None` | Yes | Required and non-empty when `basis = "assumption"` and `assumption_kind = "user"` (FR-SEN-10). |
| `evidence_ids` | `list[Id]` | Yes; may be empty | |

**`InputRef`** †:

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `kind` | `Literal["fact", "profile_parameter", "quote", "evidence", "run_output", "config"]` | Yes | Mirrors the reference kinds in FR-TRC-01: fact, profile-parameter, quote, and evidence IDs. `run_output` and `config` are † additions for values passed between stages and for rule thresholds. |
| `id` | `Id`, or `TraceId` when `kind = "run_output"` | Yes | |
| `path` | `JsonPointer \| None` | Yes | RFC 6901 pointer into the referenced record (e.g., `/legs/0/travel_hours`); `null` means the whole record (P-07). |

**`run_output` references** (owner decision D-F, 2026-10-31): `id` is the `trace_id` of the trace entry that produced the referenced output, and `path` is required and must equal that entry's `output_ref`. A `run_output` reference resolves to exactly one trace entry of the same run; otherwise it is unresolved and fails validation. References carry no run ID, so they are resolved against exactly one run's trace, in which each `output_ref` is produced by exactly one entry. Because trace IDs are derived from output pointers (T-1), `id` equals `trace_id_for(path)`; `build_trace` enforces it.

**`SupportingInput`** (a reference plus a snapshot of the value and basis read at calculation time; it has no `source` field, because the referenced record's `source` is fixed at creation and resolved through `ref`):

| Field | Type | Required |
|-------|------|----------|
| `ref` | `InputRef` | Yes |
| `basis` | `Basis` | Yes |
| `value` | JSON value | Yes |
| `rule_ids` | `list[str]` | Yes; the formula or rule IDs that consumed this input (spec §7.1) |

### 1.4 Version references

**`VersionSet`** is required on every run, dossier, routing decision, and relevant audit entry (ARCH-09, FR-AUD-02).

| Field | Type | Value or rule |
|-------|------|---------------|
| `analyzer_id` | `str` | e.g., `transport_disruption` |
| `analyzer_version` | `str` | Value not defined: **P-08** |
| `ttce_time_version` | `str` | `ttce-time-v1` (spec §9.2) |
| `ttce_cost_version` | `str` | `ttce-cost-v1` (spec §9.3) |
| `ttce_quote_version` | `str` | `ttce-quote-v1` (spec §9.6): the quote rules TQ-01 to TQ-03 change both cost and transit, so they carry their own version. Required (V-1a, owner decisions 2026-10-31) |
| `clock_conventions_version` | `str` | `clock-v1` (owner-approved 2026-10-31; P-08 for the clock) |
| `recovery_planner_version` | `str` | `recovery-planner-v1`. Required (owner-approved 2026-10-31; C-11) |
| `compliance_engine_version` | `str` | `compliance-engine-v1`: the version of `CMP-AGG-01`, the engine's aggregate rule (FR-GDP-03). Required (G-1v, owner decisions 2026-10-31) |
| `interpreter_derivation_version` | `str` | `sen-derivation-v1`: the version of `SEN-DER-01`, the Scenario Interpreter's derivation rule (FR-SEN-11). Required (owner decision 2026-10-31) |
| `rule_packs` | `list[{rule_pack_id: str, rule_pack_version: str, rule_set_version: str}]` | e.g., `gdp_cold_chain_demo`, version `v2`. `rule_pack_version` identifies the rule definitions and `rule_set_version` (FR-GDP-05) the threshold config; they are distinct strings and both are recorded (C-09, owner decision 2026-10-31). |
| `dataset_version` | `str` | The dataset is named `sim-network-v1`. Whether that name is also the version string is **P-08**. |

### 1.5 Errors

Pure components return typed results. They raise exceptions only for contract violations. Domain validation failures are returned as `ContractError` values, which the orchestrator maps to HTTP statuses (architecture §9.4).

**`ContractError`** †:

| Field | Type | Required |
|-------|------|----------|
| `code` | `str` (see §12) | Yes |
| `field` | `str \| None` | Yes; names the offending field when there is one (FR-SEN-03, FR-WS-05) |
| `message` | `str` | Yes; never contains secrets (NFR-05) |

### 1.6 Record-level `source` and `basis` (FR-API-20, AC-11)

FR-API-20 requires every response containing domain data to include `source` per record, and `basis` (plus `supporting_inputs` for derived values) on every fact, estimate, and claim. AC-11 requires every record to include `source`, with every MVP `source` being `simulated` or `user_input`. The contracts satisfy this as follows:

1. **Required `source` on every record model.** Each of these models has a required `source: Source` field, even where its table in this document does not repeat the row: `Fact`, `Scenario`, `ClarificationQuestion`, `RoutingDecision`, `CoverageReport`, `EvidenceRecord`, `SupplyOption`, `Quote`, the §7.6 network entities in `ReferenceData`, `TransportEstimate`, `CostLine`, `InventoryImpact`, `UnknownInventoryImpact`, `CandidateEvaluation`, `ComplianceResult`, `Workspace`, `Variant`, `Run`, `ComparisonView`, `ReplayReport` (Should), `Dossier`, `MaterialClaim`, `TraceEntry`, the decision record (§11.3), and `AuditEntry`. `TracedValue` and `InputValue` also carry `source` on each value.
2. **Required `basis`, and `supporting_inputs` for derived values.** Spec §7.1 says every fact, input value, estimate, and material claim carries a `basis`. A derived value carries `supporting_inputs`: the input values with their bases, plus formula or rule IDs. `SupportingInput` (§1.3) holds exactly those fields: `ref`, `basis`, `value`, `rule_ids`. FR-API-20, NFR-07, and AC-11 require all of this in responses. Representation by model:

   | Model | `basis` | Derived-value provenance | Other references (not substitutes for `supporting_inputs`) |
   |-------|---------|--------------------------|------------------------------------------------------------|
   | `Fact` | Required | `supporting_inputs`, non-empty when `basis = "derived"` | `derived_from`: parent fact IDs, required when `extraction_method = "derived"` |
   | `InputValue` | Required | `supporting_inputs`, non-empty when `basis = "derived"` | `ref`: origin of this value |
   | `TracedValue` | Required | `supporting_inputs`, non-empty when `basis = "derived"`, plus `basis_summary` (spec §7.1) | `trace_id` |
   | `MaterialClaim` | Required | Claim-level `supporting_inputs`, non-empty when `basis = "derived"`. If `value` is present, `value.supporting_inputs` too, and the two are equal (P-51, resolved §10.4). | `references` (ID lists; `trace_ids` non-empty when derived, FR-DOS-02) |
3. **Allowed `source` values in responses.** In the default configuration (`TRACE_LLM_ENABLED=false`, simulated data adapter), response validation rejects any `source` other than `simulated` or `user_input`, except `trace_workflow` on workflow-only records (AC-11, amended). `sap_genai_hub` is permitted only on LLM-generated text, and only when that integration is verified and enabled (spec §7.1). `sap_hana_cloud` never occurs in the MVP.
4. **`basis` and `source` are different.** `basis` says how a value is known or obtained (spec §7.1). `source` says which system it originated in (spec §7.1; `CLAUDE.md` §8.1). A value with `basis = "derived"` therefore does not, by itself, determine its `source`. The SIMULATED ESTIMATE label (spec §7.1) is derived from the bases of a value's supporting inputs; it is not a `source` assignment rule. The `Source` enum is unchanged.

5. **Established `source` assignments.**

   | Record or value | `source` | Established by |
   |-----------------|----------|----------------|
   | Values that originate directly from the user through the API: scenario-input facts, clarification answers, workspace edits, and user-entered quotes and supply options. **Excludes** facts first proposed by the LLM (`extraction_method = "llm_proposed"`), even after a user confirms them; their `source` stays unresolved (item 6, C-10). | `user_input` | The user is the originating system (spec §7.1, `CLAUDE.md` §8.1) |
   | Client-submitted evidence records | `user_input` | Same; §9.3 |
   | Records and values read from the Simulated Data Adapter: `sim-network-v1`, simulated master data, adapter-supplied evidence and supply options | `simulated` | Spec §7.1, §7.6 |
   | The simulated execution record | `simulated` | FR-ORC-07, AC-07 (stated explicitly) |
   | LLM-generated text (Optional) | `sap_genai_hub`, only when that integration is verified and enabled | Spec §7.1, `CLAUDE.md` §8.1 |
   | Any MVP record | Never `sap_hana_cloud`; never an SAP source on simulated records | Spec §7.1, NFR-07 |
   | Values whose data origin is a simulated fixture, **including when submitted through the normal intake path** (the orchestrator sets `data_origin = simulated_fixture`, §2.3; I-1). This overrides the first row: the intake method never overrides the data's origin. | `simulated` | Owner decision, 2026-10-31 (spec §7.1) |
   | Every derived value and every record TRACE computes or assembles, including `Scenario`, `Workspace`, and `Variant`: `simulated` if any supporting input is `simulated`; `user_input` if all are `user_input`. Supporting inputs are the complete data dependencies; configuration is excluded. | Propagated | Owner decision D-A, 2026-10-31 (spec §7.1); helper `propagate_source` |
   | Workflow-only records with no data lineage: template-only `ClarificationQuestion`s (missing-input, analyzer-choice), the decision record (§11.3), pure state-transition audit entries (§11.7) | `trace_workflow` | Owner decisions D-B to D-D, 2026-10-31 |
   | `ClarificationQuestion`s that show data (conflict values, a keyword suggestion), `RoutingDecision`, `CoverageReport` | Propagated over the data they show or consulted | Owner decisions D-A, O3a, 2026-10-31 |
   | Audit entries: user actions → `user_input`; entries summarizing a data record → that record's source; LLM outputs → `sap_genai_hub` | As listed | Owner decisions, 2026-10-31; FR-AUD-06 |

6. **Resolved (C-10, 2026-10-31).** Item 5 now assigns a `source` to every record category. Unknown values follow two rules: an unknown caused by an evaluated input lists that input in `supporting_inputs`; an unknown caused by absent information names the missing data in `unknown_reason` (data never supplied cannot be referenced).

7. **Still open.**
   - **D-E2 (open):** whether an unknown result can have no contributing data inputs. Recorded finding: every inspected M2–M5 unknown-producing path reads at least one data input (`tests/regression/test_unknown_inputs.py`). Exception found per output (M7 batch 7B-4): with no shipment at all, the TTCE's TC-01 charge quantities read no data input; the contract-facing cost is refused there (§4.4), while the cost total itself still reads its line items. Likewise (batch 7B-5), with no candidates the Planner's cost comparability reads no data input, and the contract-facing `PlannerResult` was refused. **Both exceptions are resolved (owner decisions D3 and D4, 2026-11-01):** a route plan always carries its shipment, "unknown" included, so unknown charge quantities cite that answer; the declared supply-option list is an input, so with no candidates cost comparability is a plain `null` with no entry (no ranking was applied) and the `null` recommendation (REC-SELECT-01) cites the list. This is not a universal guarantee; D-E2 is revisited when the M8 analyzer's unknown-producing paths exist. Meanwhile `propagate_source` fails closed on an empty input set, and no source is invented. D-E2 does not block independent M7 work.
   - Facts first proposed by the optional LLM: deferred with that functionality.
   - Precedence among SAP sources: a separate decision; `propagate_source` raises on SAP inputs.
   - Contract-facing outputs are no longer blocked by C-10; they still have to be built.

### 1.7 Fact

From spec §7.3.

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `fact_id` | `Id` | Yes | |
| `name` | `str` | Yes | Must match an analyzer input-schema name, or the fact is `unmapped` (FR-SEN-03) |
| `value` | JSON value | Yes | Type checked against the input schema |
| `unit` | `str \| None` | Yes | P-06 vocabulary (owner-approved; §13) |
| `basis` | `Basis` | Yes | |
| `source` | `Source` | Yes | |
| `evidence_ids` | `list[Id]` | Yes; may be empty | |
| `extraction_method` | `ExtractionMethod` | Yes | |
| `confirmation` | `Confirmation` | Yes | Only `confirmed` facts are used in calculations (spec §7.3) |
| `entered_by` | `Id` | Yes | Session user ID, or a component name for adapter and derived facts |
| `entered_at` | `UtcTimestamp` | Yes | |
| `derived_from` | `list[Id]` | Required when `extraction_method = "derived"` | Parent fact IDs (spec §7.3) |
| `supporting_inputs` | `list[SupportingInput]` | Yes; may be empty | Required non-empty when `basis = "derived"` (spec §7.1; FR-API-20, NFR-07, AC-11). This is not interchangeable with `derived_from`. `derived_from` lists parent fact IDs; `supporting_inputs` carries the input values, their bases, and the formula or rule IDs. The two rules are checked separately: `basis = "derived"` requires `supporting_inputs`, and `extraction_method = "derived"` requires `derived_from`. |
| `assumption_kind`, `rationale` | as in `InputValue` | Required when `basis = "assumption"` | |
| `mapping_status` † | `Literal["mapped", "unmapped"]` | Yes | Spec requires that unmapped facts be stored and listed (FR-SEN-03) but defines no field: **P-09** |
| `superseded_by` † | `Id \| None` | Yes | Architecture ADR-30 (Recommended) |

---

## 2. Scenario Interpreter (Disruption Sentinel)

### 2.1 Responsibility

Runtime intake. It records facts with their basis, suggests a scenario type from keywords, applies schema-defined derivations, and identifies missing inputs, unconfirmed proposals, unaccepted bases, and conflicts. It generates clarification questions and processes answers (spec §6.2, FR-SEN-01 to FR-SEN-13).

### 2.2 Execution boundary

Pure and deterministic. It is called only by the orchestrator, receives `now` and an ID generator, and does no persistence or I/O. It never calls the LLM. Optional LLM proposals arrive as already-validated `proposed` facts (FR-LLM-06, FR-LLM-08). Idempotency (FR-SEN-14), duplicate-shipment checks (FR-SEN-15), and withdrawal (FR-SEN-16) need stored data, so they belong to the orchestrator (§10).

### 2.3 Operation `interpret`

**Input `InterpretRequest`**

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `scenario_input` | `ScenarioInput` | Yes | Spec §7.2; see below |
| `existing_scenario` | `Scenario \| None` | Yes | `null` on first submission; the stored scenario when intake re-runs |
| `analyzer_schemas` | `list[AnalyzerSchemaRef]` | Yes | From the registry: `analyzer_id`, `version`, `scenario_types`, `subtypes`, `input_schema` |
| `recognized_types` | `list[ScenarioType]` | Yes | Includes types without analyzers (spec §4.4) |
| `keyword_table` | `KeywordTable` | Yes | Versioned config (FR-SEN-05). Structure is **P-10**. |
| `adapter_facts` | `list[Fact]` | Yes; may be empty | Facts from the data adapter, with basis `simulated` and method `adapter`, used to detect FR-SEN-13 conflicts |
| `coverage_findings` | `list[CoverageAssessment]` | Yes; may be empty | Analyzer-detected missing inputs and conflicts, e.g., direct arrival versus TTCE arrival (FR-SEN-11, EC-SEN-15; architecture ADR-29) |
| `actor_id` | `Id` | Yes | From the session |
| `now` | `UtcTimestamp` | Yes | Injected |
| `data_origin` † | `Literal["user", "simulated_fixture"]` | Yes | Set only by the orchestrator, never from request content: a fixture loader passes `simulated_fixture`, so every structured fact gets basis `simulated` and therefore source `simulated`; otherwise structured facts are `user_provided`. Clarification answers and confirmations are always the user's. A request field of that name is rejected as an unknown field (I-1, owner decision 2026-10-31) |

**`ScenarioInput`** (spec §7.2)

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `scenario_id` | `ClientScenarioKey` | Yes | Client-supplied idempotency key (spec §7.2) |
| `description` | `str \| None` | One of these two | Stored verbatim (FR-SEN-02) |
| `structured_facts` | `dict[str, {value: JSON, unit: str \| None}] \| None` | One of these two | Whether intake facts may carry `evidence_ids` or assumption markers is **P-11** |
| `declared_type` | `ScenarioType \| None` | Optional | |
| `declared_subtype` | `ScenarioSubtype \| None` | Optional | |
| `dataset_ref` | object \| `None` | Optional | Selects simulated-dataset records (product, nodes, route profiles). Structure is **P-12**. |
| `evidence` | `list[EvidenceInput]` | Optional | §9 |
| `candidate_options` | `list[SupplyOptionInput]` | Optional | §6 |
| `quotes` | `list[QuoteInput]` | Optional | §4 |

**Output `InterpretResult`**

| Field | Type | Notes |
|-------|------|-------|
| `scenario` | `Scenario` | See below |
| `new_facts` | `list[Fact]` | For persistence and audit by the orchestrator |
| `questions_raised` | `list[ClarificationQuestion]` | |
| `errors` | `list[ContractError]` | Non-empty means the input was rejected and nothing should be persisted except the audit of the rejection |

**`Scenario`** (spec §7.3)

| Field | Type | Notes |
|-------|------|-------|
| `scenario_id` | `ClientScenarioKey` | Equals the decision ID (spec §7.8) |
| `description` | `str \| None` | Verbatim |
| `scenario_type` | `ScenarioType \| None` | |
| `scenario_subtype` | `ScenarioSubtype \| None` | |
| `type_status` | `TypeStatus` | |
| `type_suggestions` † | `list[{type: ScenarioType, subtype: ScenarioSubtype \| None, matched_keywords: list[str]}]` | The spec requires a deterministic suggestion but does not say how multiple matches are represented: **P-13** |
| `facts` | `list[Fact]` | |
| `evidence_ids` | `list[Id]` | |
| `missing_inputs` | `list[MissingInput]` | |
| `conflicts` | `list[Conflict]` | |
| `clarification_questions` | `list[ClarificationQuestion]` | |
| `state` | `DecisionState` | Set by the orchestrator, not the interpreter |

**`MissingInput`** †: `{input_name: str, analyzer_id: str, reason: Literal["missing", "unconfirmed_proposal", "unaccepted_basis", "answered_unknown"]}`. The four reasons are the FR-SEN-08 categories, plus an explicit `unknown` answer (FR-SEN-10).

**`Conflict`** †: `{conflict_id: Id, input_name: str, values: list[{value: JSON, basis: Basis, ref: InputRef}], origin: Literal["derived_vs_direct", "adapter_vs_user", "analyzer_finding"]}`. The origins correspond to FR-SEN-11, FR-SEN-13, and architecture ADR-29.

**`ClarificationQuestion`** (spec §7.3)

| Field | Type | Notes |
|-------|------|-------|
| `question_id` | `Id` | |
| `target` | `{input_name: str} \| {conflict_id: Id} \| {type_confirmation: true} \| {analyzer_choice: true}` | Type confirmation comes from FR-RTE-02 and analyzer choice from FR-RTE-06 |
| `prompt` | `str` | Generated from a template. The template set is **P-14**. |
| `reason` | `str` | Which analyzer needs the input, and for which result |
| `accepted_answer_forms` | `list[Literal["value", "unknown", "assumption"]]` | All three for input questions (FR-SEN-09). Option lists for type and analyzer-choice questions. |
| `options` | `list[str] \| None` | For a type question: registered types, recognized types without analyzers, and "none of these" (FR-RTE-02) |

### 2.4 Operation `apply_answers`

**Input `ApplyAnswersRequest`**

| Field | Type | Required |
|-------|------|----------|
| `scenario` | `Scenario` | Yes |
| `answers` | `list[ClarificationAnswer]` | Yes; may be empty if only confirmations are sent |
| `confirmations` | `list[{fact_id: Id, confirm: bool}]` | Yes; may be empty |
| `type_confirmation` | `{scenario_type: ScenarioType \| Literal["none_of_these"], subtype: ScenarioSubtype \| None} \| None` | Yes |
| plus `analyzer_schemas`, `recognized_types`, `keyword_table`, `adapter_facts`, `coverage_findings`, `actor_id`, `now` | as in `interpret` | Yes |

**`ClarificationAnswer`** †: `{question_id: Id, form: Literal["value", "unknown", "assumption"], value: JSON | None, unit: str | None, rationale: str | None, evidence_ids: list[Id]}`.

**Output:** `InterpretResult`, as for `interpret`.

### 2.5 Validation and behavior rules

| Rule | Behavior | Source |
|------|----------|--------|
| Neither `description` nor `structured_facts` | Error `SCENARIO_INPUT_EMPTY` (422) | FR-SEN-01 |
| Structured fact type or unit error | Error `FIELD_INVALID` (422) naming the field | FR-SEN-03 |
| Structured fact name not in any schema | Stored as `unmapped`; never used in calculations | FR-SEN-03 |
| Description: general rule | Stored verbatim and never parsed for instructions. In offline mode (the default: `TRACE_LLM_ENABLED=false`, no network), the interpreter creates **no** facts from the description: no numbers, no entities such as products, shipments, or network elements, and no dates. The only other deterministic output from the text is the keyword-based type suggestion (FR-SEN-05), which is a routing hint, not a fact. | FR-SEN-02, FR-SEN-05, FR-SEN-06 |
| Description: LLM proposals | Not available offline. Only when the LLM is verified and enabled, validated proposals arrive as `proposed` facts with method `llm_proposed` (§11.8). | FR-LLM-06, FR-LLM-08 |
| Type suggestion | Deterministic keyword match against the versioned table. Result `type_status = "suggested"`, or `"unknown"` with no match. Network elements are never inferred from text. | FR-SEN-05 |
| Declared type | `type_status = "declared"`. A declared value outside `ScenarioType` is rejected with `FIELD_INVALID` (Recommended; the spec only defines the enum). | Spec §7.2 |
| Type confirmation | `confirmed`. "None of these" sets the type to `other`. | FR-RTE-02, EC-RTE-02 |
| `name: value` lines: the only offline exception | **Should** (FR-SEN-07). If implemented, the interpreter may parse explicit `name: value` lines whose `name` matches an input name in a candidate analyzer's schema. Lines that do not match are not parsed. Each parsed line becomes a fact with `confirmation = "proposed"` and method `key_value_parse`. A proposed fact is **never** used in calculations, coverage assessment, or to satisfy a missing input until a user confirms it through `apply_answers`; it then becomes `user_provided` (§2.5, "Confirming a proposed fact"). The matching rules (case, whitespace, value and unit syntax) are **P-49**. The basis of a proposed fact before confirmation is **P-50**. | FR-SEN-07, spec §7.3 |
| Missing-input detection | Runs once the type is known; lists the four `MissingInput` reasons | FR-SEN-08 |
| Questions | One per missing input or conflict, from templates | FR-SEN-09 |
| Value answer | New fact, `basis = "user_provided"`, `source = "user_input"`, method `clarification_answer`, `confirmed` | FR-SEN-10 |
| `unknown` answer | No fact value is created. The input stays missing with reason `answered_unknown`. Never defaulted. | FR-SEN-10, EC-SEN-08 |
| Assumption answer | `basis = "assumption"`, `assumption_kind = "user"`, rationale required, else `ASSUMPTION_RATIONALE_REQUIRED` (422) | FR-SEN-10, EC-SEN-10 |
| Confirming a proposed fact | `confirmation = "confirmed"` with `basis = "user_provided"` (spec §7.1: "confirmed by an authenticated user"). Rejecting it leaves it unused. | Spec §7.1, §7.3 |
| Derivations | Schema-defined only, e.g., `new_arrival_day = original_arrival_day + delay_days`, giving a fact with `basis = "derived"`, `derived_from`, and `supporting_inputs` listing each parent with its basis and value under `SEN-DER-01`. A derivation reads direct inputs only (the interpreter never derives from a derived fact). Each active derived fact is traced by `SEN-DER-01` (§10.4) | FR-SEN-11 |
| Derived vs. direct conflict | Conflict question; neither value is chosen | FR-SEN-11, EC-SEN-07 |
| Adapter vs. user conflict | Conflict question; neither silently overrides | FR-SEN-13, EC-SEN-13 |
| Event defaults | Never created, e.g., no default closure duration or delay | FR-SEN-12, EC-SEN-11 |
| Unknown `question_id` | Error. The code and HTTP status are **P-15** (recommended `UNKNOWN_REFERENCE`, 422). | Not specified |

### 2.6 Example

```json
{
  "scenario": {
    "scenario_id": "scn-001",
    "description": "Red Sea disruption is forcing reroutes on our cold-chain lane.",
    "scenario_type": "transport_disruption",
    "scenario_subtype": "route_disruption",
    "type_status": "suggested",
    "type_suggestions": [{"type": "transport_disruption", "subtype": "route_disruption", "matched_keywords": ["Red Sea"]}],
    "facts": [],
    "missing_inputs": [],
    "clarification_questions": [
      {"question_id": "q-1", "target": {"type_confirmation": true},
       "prompt": "Please confirm the scenario type.", "reason": "Routing requires a confirmed type (FR-RTE-02).",
       "accepted_answer_forms": ["value"],
       "options": ["transport_disruption", "tariff_change", "supplier_outage", "demand_shock", "none_of_these"]}
    ]
  },
  "errors": []
}
```

Missing inputs are listed only after the type is confirmed (FR-SEN-08). No delay or network element is created from the text (EC-SEN-11).

---

## 3. Analyzer Router and analyzer interface

### 3.1 Responsibility

Maintains the analyzer registry, asks each registered analyzer to assess coverage, and returns a deterministic routing decision or a coverage report (spec §6.5, FR-RTE-01 to FR-RTE-09).

### 3.2 Execution boundary

Pure. Called by the orchestrator. It calls analyzers' `assess_coverage` as pure functions (architecture §3.2 View A). It does no persistence and no I/O; the orchestrator audits every routing decision (FR-RTE-03).

### 3.3 Registry entry `AnalyzerRegistration`

Exposed through `GET /analyzers` (FR-RTE-01).

| Field | Type | Required |
|-------|------|----------|
| `analyzer_id` | `str` | Yes |
| `version` | `str` | Yes (**P-08** for the value) |
| `scenario_types` | `list[ScenarioType]` | Yes |
| `subtypes` | `list[ScenarioSubtype]` | Yes |
| `input_schema` | `list[InputSchemaField]` | Yes |
| `control_catalog_definition` | `list[ControlDefinition]` | Yes (FR-API-06) |

The production registry contains only `transport_disruption` (FR-RTE-01). A test-only stub may exist only in test registries (AC-24).

**`InputSchemaField`** (spec §6.4)

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `name` | `str` | Yes | |
| `type` | `str` | Yes | The type vocabulary is **P-16** |
| `unit` | `str \| None` | Yes | P-06 vocabulary (owner-approved; §13) |
| `required` | `bool` | Yes | |
| `required_group` † | `str \| None` | Yes | The spec has "one of" requirements, e.g., current-plan arrival is `new_arrival_day` **or** a route plan (spec §10.4). How to express this is **P-17**. |
| `accepted_bases` | `list[Basis]` | Yes | For `transport_disruption` required inputs: `user_provided`, `verified_evidence`, `unverified_evidence`, `assumption`, `simulated`, `derived` (spec §10.4) |
| `derivation` | `str \| None` | Yes | e.g., `original_arrival_day + delay_days` (spec §10.4) |
| `allows_unknown` † | `bool` | Yes | Whether the value may be `unknown`. Required inputs: false (FR-WS-13). Event inputs such as a closure duration: true. |

**`ControlDefinition`** (FR-WS-12, spec §10.9 control catalog)

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `control_id` † | `str` | Yes | |
| `label` | `str` | Yes | e.g., "Disruption: closure" |
| `sets` | `list[str]` | Yes | Input names it sets |
| `dependent_outputs` | `list[str]` | Yes | Rule IDs, or output references as `JsonPointer`s (which start with `/`) (P-07) |
| `mvp_status` † | `Literal["supported", "deferred", "unsupported"]` | Yes | From the catalog's "MVP status" column |
| `status_label` | `str \| None` | Yes | e.g., "Deferred: tariff analyzer not implemented" (FR-WS-11) |

**`EvaluatedControl`**: a `ControlDefinition` plus `enabled: bool`, `disabled_reason: str | None`, and `element_scope` † (per-element enablement, such as weather on PORT-D disabled, weather on SEG-EURASIA-RAIL enabled). Produced by `control_catalog(scenario, data)` and returned by `GET /workspaces/{id}` (FR-API-08).

### 3.4 Analyzer interface

This follows spec §6.4. All operations are pure.

| Operation | Input | Output |
|-----------|-------|--------|
| `analyzer_id`, `version` | — | `str`, `str` |
| `scenario_types`, `subtypes` | — | lists |
| `input_schema` | — | `list[InputSchemaField]` |
| `control_catalog(scenario, data)` | `Scenario`, `ReferenceData` | `list[EvaluatedControl]` |
| `assess_coverage(scenario)` | `Scenario`, plus `ReferenceData` where needed for conflict checks (architecture ADR-29) | `CoverageAssessment` |
| `required_data(scenario)` | `Scenario` | `list[DataRequest]` (structure is **P-18**) |
| `run(inputs, data)` | `EffectiveInputs`, `ReferenceData` | `AnalyzerRunOutput` (§3.6) |
| `ranking_keys` | — | The six-key policy (§6.5) |
| `dossier_content(run)` | `AnalyzerRunOutput` | `list[MaterialClaim]` for dossier sections 3 and 4 (§10.4) |

**`CoverageAssessment`**: `{analyzer_id: str, analyzer_version: str, result: CoverageResult, reasons: list[str], missing_inputs: list[MissingInput], conflicts: list[Conflict]}`.

`ReferenceData` holds the simulated-dataset records requested via `required_data`, with `basis = "simulated"` and `source = "simulated"` unless overridden (spec §7.6). Its structure mirrors spec §7.6 entities.

**Implemented (M8 batch 8B, owner-approved recommendations 2026-11-01):**

- **Record shape.** Each dataset record carries one record-level `ref` (`profile_parameter`, its own ID), `basis`, and `source`, and its plain fields are read by RFC 6901 path into it, the pattern of the TTCE and supply-option records (batch 7B-4, D1), rather than an `InputValue` per field. `ReferenceData` (`app/models/reference.py`) holds route profiles, nodes (delay tables) and node authorizations, segments, TCUs, carriers, climate profiles, and shipments.
- **`DataRequest` (P-18).** `{entity_type, ids: list | None}`; `None` asks for every record of the type, because route-profile IDs are only known after lookup. `transport_disruption.required_data` requests nothing without a route plan; with one, the whole network and the affected shipment.
- **Adapter.** `app/adapters/simulated.py::SimulatedDataAdapter` loads `app/data/simulated/sim-network-v1/` (JSON with a version manifest, ADR-10), validates every file (`app/models/network.py`), and raises `DatasetInvalid` on a missing or invalid file. An unknown requested ID is `UnknownRecord`. The dataset is the TF-1 network, moved from the test fixture; node labels and types, which TF-1 does not give, are absent.
- **`run(inputs, data)`.** `app/analyzers/transport_disruption/run.py::run` maps `EffectiveInputs` and `ReferenceData` (`inputs.py`) onto `TransportRunInputs`, then runs; `inputs.compliance_request` builds every candidate's compliance subject. Scenario values are their facts; a member of a list-valued fact (a disruption, weather condition, receipt, candidate option, ambient override) is that fact at the member's index (`/0`, a record ref path allowed only for list members). Spec defaults without a fact (`mode_selection`: all modes that have profiles; no excluded profiles; with a route plan and no `candidate_options`, no supply options; expected ambient unknown without a season or override) are `config` inputs of `transport_disruption-v1`, basis `assumption` (model convention), never a propagated source. A route plan's shipment quantity and packaging come from their facts, "unknown" included, else the affected shipment's record (D3).
- **Open (owner decision needed):** declared temperature excursions have no default. GDP-TEMP-02 reads nothing but them and a threshold, so "none declared" must be a citable fact, an empty list included, like the supply-option list (D4); until decided, a route-plan run without `temperature_excursions` fails closed (`RunInputsInvalid`).
- **Open (spec gap):** a current plan whose route profile is excluded (for example by `mode_selection`) is never estimated, so the baseline has no Day A. The run refuses it with `TransportRunError` until the owner decides. Malformed list members and model errors in mapped inputs are reported as `RunInputsInvalid` naming the input.

### 3.5 Operation `route`

**Input `RouteRequest`**: `{scenario: Scenario, registry: list[AnalyzerRegistration], recognized_types: list[ScenarioType], reference_data: ReferenceData}`.

**Output `RoutingDecision`**

| Field | Type | Notes |
|-------|------|-------|
| `outcome` | `Literal["routed", "needs_clarification", "coverage_unavailable"]` | |
| `target_state` | `DecisionState` | `DETECTED`, `NEEDS_CLARIFICATION`, or `COVERAGE_UNAVAILABLE` |
| `selected_analyzer` | `{analyzer_id: str, analyzer_version: str} \| None` | Set only when `routed` |
| `assessments` | `list[CoverageAssessment]` | Every registered analyzer, in registry order. The order does not affect the outcome (spec §6.5 rule 2). |
| `analyzer_choice_question` | `ClarificationQuestion \| None` | When more than one analyzer is `supported` (FR-RTE-06) |
| `coverage_report` | `CoverageReport \| None` | When `coverage_unavailable` |

**`CoverageReport`** (FR-RTE-08)

| Field | Type | Notes |
|-------|------|-------|
| `statement` | `str` | Exactly: "TRACE has no analytical coverage for this scenario and has not produced a recommendation." |
| `facts_understood` | `list[Fact]` | With bases |
| `scenario_type` | `ScenarioType` | |
| `registered_analyzers` | `list[{analyzer_id: str, scenario_types: list[ScenarioType]}]` | |
| `reason` | `str` | e.g., no analyzer for type; type `other`; no rule pack for regulatory profile (EC-RTE-07) |
| `missing_inputs_or_capabilities` | `list[str]` | |
| `user_options` | `list[Literal["provide_more_information", "reclassify", "withdraw"]]` † | All three (FR-RTE-08) |

### 3.6 `transport_disruption` analyzer run output

**`AnalyzerRunOutput`**: the analyzer composes the TTCE, Stock-out Clock, and Recovery Planner (architecture ADR-04).

| Field | Type | Source |
|-------|------|--------|
| `transport_estimates` | `TtceResult \| None` | `null` without a route plan (FR-TRN-09) |
| `transport_section_note` | `str \| None` | "Not available: no route plan in this scenario" when `transport_estimates` is `null` (FR-TRN-09) |
| `baseline_arrival` | `TracedValue[Day]` | Direct, derived, or the TTCE current-plan estimate (FR-TRN-03). `basis = "unknown"` if the current plan is `transit_unknown`. |
| `baseline_impact` | `InventoryImpact \| UnknownInventoryImpact` | §5 |
| `recovery` | `PlannerResult` | §6. Named `recovery`, not `candidates`, so pointers read `/analyzer_output/recovery/candidates/{candidate_id}` (N-1, owner decisions 2026-10-31) |
| `rule_pack_selection` | `list[{rule_pack_id: str, rule_pack_version: str}]` | `gdp_cold_chain` → `gdp_cold_chain_demo` v2 (FR-TRN-06). Exactly one pack per run (REG-1) |
| `versions` | `VersionSet` | |

**Implemented (M8 batch 8A):** `app/models/run_outputs.py::AnalyzerRunOutput` (the note is given exactly when there are no transport estimates; exactly one rule pack, recorded in `versions`) and `app/analyzers/transport_disruption/run.py::run_transport`. Its input is `TransportRunInputs` (the analyzer's resolved inputs: `TtceRequest | None`, a direct arrival `InputValue | None`, the inventory inputs, scheduled receipts, the rule-pack selection, and versions); mapping `EffectiveInputs` and `ReferenceData` onto it is batch 8B, after which `run(inputs, data)` wraps it. Because one run has one trace and the Planner reads the TTCE's traced estimates, the caller injects a trace-build function (the run's rule registry) and receives the analyzer's drafts and input sources; this package never imports `app.traces`. Baseline arrival: the TTCE current-plan arrival when the current plan is a route profile; otherwise the direct arrival, echoed from a fact or aliased from a `/derived_inputs` output. A derived arrival read by its fact ID, both sources at once (FR-SEN-11, EC-SEN-15), or neither is refused (`TransportRunError`). No transport candidates still blocks the Planner's outputs (D-E2).

### 3.7 Validation and failure rules

| Rule | Behavior | Source |
|------|----------|--------|
| Type not declared or confirmed | `needs_clarification` with a type-confirmation question; no analyzer is asked | Spec §6.5 rule 1, FR-RTE-02 |
| Exactly one `supported` | `routed` → `DETECTED` | Spec §6.5 rule 3 |
| Matching analyzer reports `needs_input` | `needs_clarification` | FR-RTE-05 |
| More than one `supported` | `needs_clarification` with an analyzer-choice question | FR-RTE-06 |
| No analyzer for type, type `other`, or all `not_applicable` | `coverage_unavailable` with a report | FR-RTE-04 |
| Missing regulatory profile | `needs_input` | FR-TRN-06 |
| Unsupported regulatory profile | `not_applicable` → coverage unavailable, reason "no rule pack for this regulatory profile" | FR-TRN-06, EC-RTE-07 |
| Closest-match fallback | Never | FR-RTE-07 |
| Analyzer raises an exception | Contract error `ANALYZER_FAILED`. The orchestrator fails closed: no state advance, error audited, no partial recommendation. | FR-RTE-09, EC-RTE-05 |

---

## 4. Transit-Time and Cost Engine (TTCE)

### 4.1 Responsibility

Estimates each transport alternative's leg timeline, total transit `T`, arrival day `A`, TCU usage, and cost breakdown using rules TT-00 to TT-10, TC-01 to TC-05, and TQ-01 to TQ-03 (spec §9; `CLAUDE.md` §4).

### 4.2 Execution boundary

Pure library (FR-TTC-01, FR-TTC-02). No persistence, I/O, clock reads, or randomness. Called by the analyzer's `run`. It returns statuses rather than errors for unknown data (FR-TTC-04). It does **not** emit HTTP responses: FR-TTC-05 table validation happens at the workspace and intake boundary (architecture ADR-19; **C-04**).

### 4.3 Input `TtceRequest`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `ready_day` | `InputValue[Day]` | Yes | Start `t = (ready_day − 1) × 24` |
| `current_node` | `InputValue[str]` | Yes | Origin of the route plan |
| `destination_node` | `InputValue[str]` | Yes | |
| `route_profiles` | `list[RouteProfile]` | Yes; may be empty | All profiles in the dataset for this origin and destination (FR-TRN-04) |
| `current_plan_profile_id` | `str \| None` | Yes | `null` when the current plan has no route profile |
| `mode_selection` | `list[ModeClass]` | Yes | Default: all modes that have profiles (spec §10.4). Filtering is on `mode_class`. |
| `excluded_profile_ids` | `list[str]` | Yes; may be empty | Route selection control |
| `nodes` | `list[Node]` | Yes | Spec §7.6, including optional delay tables |
| `segments` | `list[Segment]` | Yes | Spec §7.6, including optional delay tables |
| `disruptions` | `list[Disruption]` | Yes; may be empty | `duration_days` may be `"unknown"` |
| `weather_conditions` | `list[WeatherCondition]` | Yes; may be empty | |
| `shipment` | `{quantity: InputValue[InventoryUnits], packaging_profile: InputValue[{units_per_pallet: int, gross_kg_per_pallet: int, pallets_per_container: int}]} \| None` | Yes | Unknown, or `null`, makes cost unknown (TC-01, TC-05, EC-TTC-19) |
| `quotes` | `list[Quote]` | Yes; may be empty | Spec §9.6 |
| `analysis_start_date` | `str \| None` | Yes | Display only (TT-09) |

**`RouteProfile`**, **`Leg`**, **`Node`**, **`Segment`**, **`Tcu`**, **`Carrier`**, **`CostItem`**, **`Disruption`**, and **`WeatherCondition`** use the fields in spec §7.6. Every numeric field is an `InputValue`, so overrides keep their own basis (FR-WS-03). Leg-level fields:

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `from_node`, `to_node` | `str` | Yes | |
| `segment_id` | `str` | Yes | |
| `mode` | `LegMode` | Yes | |
| `travel_hours` | `InputValue[Hours] \| None` | One of travel hours, or both distance and speed | |
| `distance_km`, `planning_speed_kmh` | `InputValue[int] \| None` | | TT-00 `ceil(distance_km / planning_speed_kmh)`. Speed > 0 required (Recommended; not stated). |
| `arrival_handling_hours` | `InputValue[Hours]` | Yes | |
| `tcu_id` | `str \| None` | Yes | `null` makes GDP-TEMP-01 fail for transport alternatives (spec §10.8) |
| `carrier_id` | `str` | Yes | |
| `cost_items` | `list[CostItem]` | Yes; may be empty | |
| `leg_id` or index † | `int` | Yes | Legs are ordered (spec §7.6); excursions scoped to a leg need a stable reference (**P-19**) |

**`Quote`** (spec §9.6): `quote_id`, `provider_name` †, `evidence_ids`, `valid_from_day` and `valid_until_day` (or validity `"unknown"`), `total_amount` (`Money`), optional `breakdown`, optional `quoted_transit_hours`, `includes: list[str]`. Which alternative a quote applies to (a `profile_id` reference) is implied but not named: `profile_id` † (**P-20**).

**Provenance of non-numeric inputs (M7 batch 7B-4; owner-confirmed 2026-10-31).** Under C-10, a trace lists every data value its rule reads, including non-numeric ones. Implemented in `app/models/ttce_request.py`:

- `ready_day`, `current_node`, `destination_node`, `current_plan_profile_id`, `mode_selection`, and `excluded_profile_ids` are `InputValue`s (the table above gives three of them as plain values);
- each record (route profile, node or segment, disruption, weather condition, quote) carries one record-level `ref` (path `null`), `basis`, and `source`. Its plain fields (IDs, codes, conditions, delay tables) are referenced by an RFC 6901 path into the record, for example `/legs/0/tcu_id` or `/element_id`;
- numeric fields stay `InputValue`s, so an override keeps its own basis; an override must reference its own record, because one record has one source;
- delay tables stay plain fields of their node or segment record (no `InputValue` per threshold).

### 4.4 Output `TtceResult`

| Field | Type | Notes |
|-------|------|-------|
| `alternatives` | `dict[Key, TransportEstimate]` | One per route profile, keyed by `profile_id` (L-1, owner decisions 2026-10-31). Presentation order: `profile_id` by code point (PO-1) |
| `unavailable_modes` | `dict[ModeClass, {mode_class: ModeClass, reason: str}]` | Selected modes with no profile (spec §9.5); keyed by mode class |
| `versions` | `{ttce_time_version: "ttce-time-v1", ttce_cost_version: "ttce-cost-v1", ttce_quote_version: "ttce-quote-v1"}` | FR-TTC-06; V-1a |

The TTCE's trace entries (rule IDs TT-xx, TC-xx, TQ-xx) are in `Run.trace`, the only trace collection (L-2, owner decisions 2026-10-31).

**Per-output inputs (M7 batch 7B-4).** Each value lists the data its rule reads on the code path taken (spec §7.1):

- **Walk steps.** TT-01 and TT-05 read every disruption's `kind` and `element_id` (the closure filter) and the window of each closure on the step's elements. TT-02 and TT-06 read the same filter, the window of each restriction on the element, and the active restriction's `capacity_pct` and the element's capacity table. TT-03 reads every weather condition's element, the windows of those on the leg's departure node and segment, and the active condition's code, the leg mode, and the element's weather table.
- **Adjustments and leg ends.** An adjustment reads the leg start (the ready day, or the previous leg's `end_hour`), the earlier adjustments of its leg, and the steps up to its own; its intermediate value `starts_at_hour` is the hour it began. A leg's `end_hour` (TT-07) reads all of them plus travel and handling. Travel is a TT-00 output when derived; otherwise it echoes the profile value.
- **Transit.** TT-08 reads the ready day and the last leg's end. When transit is unknown, it reads the ready day and the first unreached leg's steps up to the failing one, which it records in `unknown_at_leg` and `unknown_at_rule`. When a capacity step fails, every restriction it could read is listed, because the hour is unknown there. TT-09 reads the ready day and TT-08's output. TT-10 reads every leg's `tcu_id` and the start and end of each leg using the TCU, or TT-08's unknown output.
- **Cost.** TC-01 reads the shipment quantity and packaging (`shipments` is 1 per alternative). TC-03 reads the line's condition, the leg start (or TT-08's output when the leg was never reached), every disruption's element, and the window and kind of those on the condition's element. TC-04 reads the profile ID and the current plan. TC-02 reads the rate, the charge quantity, and the line's applied entry; a `pct_of` line reads its codes and the referenced lines. TC-05 reads the profile currency, the charge quantities, every line's amount (or, for a placeholder, its applied entry), and the currency of each applicable line.
- **Quotes.** The quote-usage entry (TQ-01, TQ-02, or TQ-03 by outcome) reads the quote's validity and quoted transit and every quote's `profile_id`. Values a quote replaces are TQ-01 outputs with the quote's basis.
- **Without TT rules.** Excluded alternatives have no entries: their transit values are not-applicable placeholders caused by `excluded_profile_ids`, or by `mode_selection` and the profile's `mode_class`. When a quote supplied transit, TCU usage is a placeholder caused by the quote.

**Blocked: a request without a shipment.** With `shipment = null`, the TC-01 charge quantities read no data input, so their source cannot be determined. The contract-facing cost of every alternative is refused (`TtceOutputBlocked`, citing D-E2) rather than given an invented source. The kernel result is unchanged.

**Units** follow the owner-approved P-06 vocabulary: `hours`, `day`, `minor_units`, `kg`. `pallets`, `containers`, and `shipments` have no unit string in that set, so they are left without one.

**`TransportEstimate`** (FR-TTC-03)

| Field | Type | Notes |
|-------|------|-------|
| `profile_id` | `str` | |
| `mode_class` | `ModeClass` | |
| `is_current_plan` | `bool` | |
| `status` | `EstimateStatus` | |
| `status_reason` | `str \| None` | Required for `transit_unknown`, `unavailable`, `excluded`, and `cost_unknown` |
| `legs` | `list[LegTimeline]` | Empty for `unavailable` and `excluded` |
| `total_transit_hours` | `TracedValue[Hours]` | TT-08. `basis = "unknown"` when transit is unknown. |
| `arrival_day` | `TracedValue[Day]` | TT-09 `A = ready_day + ceil(T / 24)` |
| `arrival_hour_offset` | `TracedValue[Hours]` | `(ready_day − 1) × 24 + T` |
| `calendar_arrival_utc` | `str \| None` | Display only; only when `analysis_start_date` is given |
| `tcu_usage` | `dict[Key, TracedValue[Hours]]` | TT-10, keyed by `tcu_id`. Unknown when transit is unknown (EC-TTC-20); a placeholder (§8.3) when a quote replaced transit. Presentation order: first leg that uses the TCU, then `tcu_id` |
| `cost` | `CostBreakdown \| None` | `null` if and only if the status is `excluded` or `unavailable` |
| `not_modelled_notes` | `list[{rule_id: "TT-03", element_id: str, mode: LegMode, condition_code: str, text: str}]` | Text format: "weather effect not modelled for *mode* and *condition* at *element*" |
| `quote_usage` | `{quote_id: Key, outcome: Literal["used", "expired_not_used", "used_validity_unknown"], replaced: list[Literal["cost", "transit"]], note: str} \| None` | Traced by TQ-01 (`used`), TQ-02 (`expired_not_used`), or TQ-03 (`used_validity_unknown`). `replaced` is `[]` if and only if expired; otherwise `["cost"]` or `["cost", "transit"]`: a used quote always replaces cost, never transit alone. `null` when the alternative has no quote |
| `tt_rules_applied` | `bool` | `false` when a quote supplied transit hours (TQ-01, EC-TTC-16) |

**`LegTimeline`** †: `{leg_index: int, from_node, to_node, segment_id, mode, start_hour: Hours, end_hour: TracedValue[Hours], adjustments: dict[StepRule, dict[Key, Adjustment]], travel_hours: TracedValue[Hours], travel_derived_by_tt00: bool, handling_hours: Hours, duration_hours: Hours, tcu_id: str | None, carrier_id: str}`. `legs[i].leg_index = i + 1` (P-19). `end_hour` is traced by TT-07; `travel_hours` by TT-00 when derived, otherwise it echoes the profile value; `start_hour`, `handling_hours`, and `duration_hours` are intermediate values of the TT-07 entry. For unknown transit, timeline fields after the point of unknown are `null`, with `status_reason` explaining why (**P-22** for the exact shape).

**`Adjustment`** † (T-4c, owner decisions 2026-10-31): `adjustments` is keyed by `StepRule` (`TT-01`, `TT-02`, `TT-03`, `TT-05`, `TT-06`), then by cause: the `disruption_id` for TT-01, TT-02, TT-05, and TT-06, and the `element_id` for TT-03. Each value is `{sequence: int, element_id: str, disruption_id: str | None, condition_code: str | None, hours: TracedValue[Hours]}`: `sequence` is the 0-based application order within the leg (exactly 0..n−1, rules never going backwards), `disruption_id` is `null` and `condition_code` non-null exactly for TT-03. A leg may hold several TT-01 or TT-05 waits (EC-TTC-02, back-to-back closures); each is keyed by its own disruption, so each keeps its own trace entry, and a closure added in a variant adds a member without moving the others. TT-02, TT-03, and TT-06 hold at most one each. Disruption IDs are unique in a TTCE request (precondition).

**`CostBreakdown`**

| Field | Type | Notes |
|-------|------|-------|
| `currency` | `CurrencyCode \| None` | `null` if items use mixed currencies; the quote's currency when a quote replaced the cost. An intermediate value of the total's entry |
| `charge_quantities` † | `{pallets, gross_kg, containers, shipments: TracedValue[int]} \| None` | TC-01 (S-1, owner decisions 2026-10-31). `null` if and only if a quote replaced the cost |
| `items` | `list[CostLine]` | Profile declaration order. Known items are listed even when the total is unknown (TC-05). `[]` if and only if a quote replaced the cost |
| `total` | `TracedValue[Money]` | Traced by TC-05, or by TQ-01 with the quote's basis when the quote replaced the cost. `basis = "unknown"` with a reason when TC-05 conditions apply |
| `quote_id` † | `Key \| None` | The quote whose total replaced the modelled cost; `null` otherwise, including for an expired quote (Q-1) |
| `excluded_items` | `list[str]` | Always the spec §9.3 list: duties and tariffs, taxes, insurance, demurrage and detention, storage during waits, volumetric and minimum chargeable weight, currency conversion |

**`CostLine`** †: `{code: str, category: CostCategory, charge_basis: ChargeBasis, charge_quantity: int | None, rate: InputValue[int], amount: TracedValue[Money], applied: bool, not_applied_reason: str | None, condition: str, leg_index: int | None}`. A change fee on the current plan is listed with `applied = false` and reason "not applied: current plan" (TC-04). `charge_quantity` is a `TracedValue[int] | None`: an alias of the `charge_quantities` member its `charge_basis` names, `null` for `pct_of` lines. `rate` echoes its input. `applied` is traced by TC-03 for a conditional line and TC-04 for the change fee; on other lines it is always `true`. `amount` is traced by TC-02; it is `not_applicable` when the line is not applied.

**Quote invariants (Q-1, owner decisions 2026-10-31).** With `replaced` from `quote_usage`: `"cost"` in `replaced` ⇔ `cost.quote_id` equals the quote's ID ⇔ `cost.items = []` ⇔ `cost.charge_quantities = null`; `"transit"` in `replaced` ⇔ `legs = []` ⇔ `tt_rules_applied = false`, and then `total_transit_hours` is traced by TQ-01 with the quote's basis and every `tcu_usage` value is a placeholder whose cause is the quote. An expired quote changes nothing modelled: `cost.quote_id` is `null` and `quote_usage` is traced by TQ-02.

### 4.5 Rules (unchanged from spec §9)

| Rule | Contract behavior |
|------|-------------------|
| TT-00 | `travel_hours` or `ceil(distance_km / planning_speed_kmh)`. Neither → `transit_unknown`, reason "missing travel time" (EC-TTC-05). |
| TT-01, TT-05 | Repeat waits until no closure window applies (EC-TTC-02). An unknown-duration closure that has started → `transit_unknown`, with the reason naming the element (EC-TTC-01). |
| TT-02, TT-06 | Add the table hours. A `not_estimable` threshold → `transit_unknown` (EC-TTC-11). |
| TT-03 | Add table hours for (leg mode, condition). With no entry, add nothing and add a `not_modelled_notes` item. |
| TT-04, TT-07 | Add travel hours, then handling hours. |
| TT-08 to TT-10 | As in spec §9.2. |
| TC-01 to TC-05 | As in spec §9.3, with `round_half_up` for basis points (EC-TTC-07: 333 × 1,500 bp → 50). |
| TQ-01 to TQ-03 | As in spec §9.6. "Valid" means analysis Day 1 lies inside `[valid_from_day, valid_until_day]` (TQ-02). Whether that window is inclusive at both ends is **P-23**. |
| Status `excluded` | Profile is in `excluded_profile_ids` or its `mode_class` is not selected |
| Status `unavailable` | No profile for a selected mode |
| Temperature and climate | Never change transit or cost (spec §9.2) |

### 4.6 Preconditions (contract violations if broken)

The orchestrator and workspace guarantee these before calling the TTCE. If one is broken, the TTCE raises `TTCE_PRECONDITION_VIOLATED`, and the orchestrator fails closed.

- A capacity restriction targets an element that has a capacity-delay table (FR-TTC-05).
- A weather condition targets an element that has a weather-delay table (FR-TTC-05).
- All integers are within range, and `ready_day ≥ 1`.
- Referenced node, segment, TCU, and carrier IDs exist in the inputs.

### 4.7 Example: TF-1 V1, current plan `ALT-SUEZ` (abridged)

Values come from spec §11.2 and `CLAUDE.md` §9.3. Cost-line `code` values are illustrative †.

```json
{
  "profile_id": "ALT-SUEZ",
  "mode_class": "ocean",
  "is_current_plan": true,
  "status": "estimated",
  "legs": [
    {"leg_index": 2, "from_node": "PORT-O", "to_node": "PORT-D", "segment_id": "SEG-RED-SEA", "mode": "ocean",
     "start_hour": 72, "adjustments": [{"rule_id": "TT-01", "element_id": "SEG-RED-SEA", "hours": 264}],
     "travel_hours": 480, "handling_hours": 48, "end_hour": 864, "duration_hours": 792, "tcu_id": "TCU-REEFER-1"}
  ],
  "total_transit_hours": {"value": 888, "unit": "hours", "basis": "derived", "unknown_reason": null},
  "arrival_day": {"value": 38, "unit": "day", "basis": "derived", "unknown_reason": null},
  "tcu_usage": [{"tcu_id": "TCU-REEFER-1", "hours": {"value": 888, "basis": "derived"}}],
  "cost": {
    "currency": "EUR",
    "items": [
      {"code": "ocean_freight", "category": "freight", "amount": {"value": {"amount_minor": 300000, "currency": "EUR"}}, "applied": true},
      {"code": "disruption_surcharge", "category": "surcharge", "condition": "when_disruption_active:SEG-RED-SEA", "amount": {"value": {"amount_minor": 50000, "currency": "EUR"}}, "applied": true},
      {"code": "change_fee", "category": "change_fee", "amount": {"value": {"amount_minor": 20000, "currency": "EUR"}}, "applied": false, "not_applied_reason": "not applied: current plan"}
    ],
    "total": {"value": {"amount_minor": 450000, "currency": "EUR"}, "basis": "derived"}
  }
}
```

---

## 5. Stock-out Clock (Inventory Impact Engine)

### 5.1 Responsibility

Inventory projection and metrics for one arrival day and a set of receipts, exactly as in spec §8 and `CLAUDE.md` §3 (FR-CLK-01 to FR-CLK-09).

### 5.2 Execution boundary

Pure library (FR-CLK-09). No persistence or I/O. Called by the analyzer (baseline impact) and the Recovery Planner (candidate evaluation). **It is never called with an unknown arrival day.** When *A* is unknown, the caller produces `UnknownInventoryImpact` instead (spec §8.1: "never computed from a guessed *A*").

### 5.3 Input `ClockRequest`

| Field | Type | Required | Validation |
|-------|------|----------|------------|
| `opening_inventory` | `InputValue[InventoryUnits]` | Yes | Integer ≥ 0 (FR-CLK-01, FR-CLK-02) |
| `daily_demand` | `InputValue[InventoryUnits]` | Yes | Integer ≥ 0 |
| `safety_stock` | `InputValue[InventoryUnits]` | Yes | Integer ≥ 0 |
| `arrival_day` | `InputValue[Day]` | Yes | Integer ≥ 1; never `"unknown"` |
| `receipts` | `list[{day: InputValue[Day], quantity: InputValue[InventoryUnits]}]` | Yes; may be empty | `day ≥ 1`; quantity a non-negative integer (FR-CLK-02). Whether a zero quantity is valid is **P-24**. |

No `receipt_timing` input exists. The convention is fixed at `start_of_day` and recorded in the output (`CLAUDE.md` §3.1).

### 5.4 Output `InventoryImpact`

| Field | Type | Rule (spec §8, §8.1, §8.2) |
|-------|------|----------------------------|
| `horizon` | `{first_day: 1, last_day: Day \| None, empty: bool}` | Days 1 to *A* − 1. `empty = true` and `last_day = null` when *A* = 1. |
| `projection` | `list[DayProjection]` | One per horizon day; empty when the horizon is empty |
| `days_of_cover` | `TracedValue[int]` | `floor(opening / daily_demand)` from on-hand inventory only. `value = null` with `null_meaning = "unbounded"` when demand is 0. Independent of the horizon. |
| `breach_day` | `TracedValue[Day]` | First day with end-of-day inventory strictly below safety stock. `null` with `does_not_occur` if none in a non-empty horizon; `null` with `empty_horizon` when *A* = 1. |
| `stockout_day` | `TracedValue[Day]` | First day whose demand cannot be fully met. `null` with `does_not_occur` if none in a non-empty horizon; `null` with `empty_horizon` when *A* = 1. |
| `last_fully_covered_day` | `TracedValue[Day]` | Stock-out day − 1; last horizon day if no stock-out. `null` with `does_not_occur` if the stock-out is on Day 1; `null` with `empty_horizon` when *A* = 1. |
| `uncovered_days` | `TracedValue[int]` | Never `null`; `0` when none |
| `total_unmet_demand` | `TracedValue[InventoryUnits]` | Never `null`; `0` when none |
| `min_end_of_day_inventory` | `TracedValue[InventoryUnits]` | `null` with `empty_horizon` only when the horizon is empty |
| `extra_to_avoid_stockout` | `{quantity: TracedValue[InventoryUnits], needed_by_day: TracedValue[Day]}` | `max(0, max S(d))`; quantity never `null`. Needed by the first day with `S(d) > 0`. `needed_by_day` is `null` iff quantity is 0: `not_needed`, or `empty_horizon` when *A* = 1. |
| `extra_to_maintain_safety_stock` | `{quantity: TracedValue[InventoryUnits], needed_by_day: TracedValue[Day]}` | `max(0, max K(d))`; quantity never `null`. Needed by the first day with `K(d) > 0`, the earlier of breach and stock-out. `needed_by_day` is `null` iff quantity is 0: `not_needed`, or `empty_horizon` when *A* = 1. |
| `prevents_stockout` | `bool` | `S(d) ≤ 0` on every horizon day (true for an empty horizon) |
| `maintains_safety_stock` | `bool` | `K(d) ≤ 0` on every horizon day (true for an empty horizon) |
| `ignored_receipts` † | `list[{day, quantity}]` | Receipts on or after Day *A* (spec §8.2) |
| `receipt_timing` | `Literal["start_of_day"]` | |
| `clock_conventions_version` | `str` | `clock-v1` |

**`DayProjection`**: `{day: Day, receipts: InventoryUnits, demand: InventoryUnits, demand_met: InventoryUnits, unmet_demand: InventoryUnits, end_of_day_inventory: InventoryUnits}` (FR-CLK-03).

The Clock's trace entries (rule IDs `CLK-01` to `CLK-08`, version `clock-v1`; spec §8.3, C-08 resolved) are in `Run.trace`, the only trace collection (L-2, owner decisions 2026-10-31). `horizon`, `projection`, and `ignored_receipts` are each one CLK-01 entry; every other field above has its own entry.

**`UnknownInventoryImpact`** †: `{status: "unknown", reason: str, source: Source, supporting_inputs: list[SupportingInput]}`. This is produced by the caller, never by the Clock, when *A* is unknown (FR-TRN-03, AC-34). It is a placeholder (§8.3): `supporting_inputs` is non-empty and names the cause, such as the unknown arrival (T-4b, owner decisions 2026-10-31).

**Per-output inputs (M7 batch 7B-2).** Each Clock value's trace entry lists exactly the data inputs the kernel reads for it, on the code path taken (spec §7.1), and its `source` is propagated over them:

| Output | Inputs |
|--------|--------|
| `horizon` | Day *A* |
| `projection` | Day *A* and the day of every receipt (the receipt filter); opening inventory, daily demand, and in-horizon receipt quantities when the horizon is not empty |
| `ignored_receipts` | The receipt filter, and the quantity of each ignored receipt |
| `days_of_cover` | Opening inventory and daily demand; only daily demand when it is 0 |
| `breach_day` | The projection (run output); safety stock when the horizon is not empty |
| `stockout_day`; `uncovered_days`, `total_unmet_demand`, `min_end_of_day_inventory` | The projection (run output) |
| `last_fully_covered_day` | The horizon (run output); the stock-out day (run output) when the horizon is not empty |
| `extra_to_avoid_stockout`, `prevents_stockout` | The receipt filter and the projection's flows (`S(d)` as an intermediate value) |
| `extra_to_maintain_safety_stock`, `maintains_safety_stock` | As above, plus safety stock when the horizon is not empty (`K(d)` as an intermediate value) |

An ignored receipt's day is read (it decides the receipt is ignored), but its quantity only by `ignored_receipts`. The record-level `source` of `InventoryImpact` is propagated over every input of the request, which equals the propagation over its entries' sources.

### 5.5 Invariants (must be tested)

- Integers only. End-of-day inventory is never below 0. Unmet demand is not carried forward.
- Receipts are applied at the start of their day, before demand. Receipts on or after Day *A* are ignored.
- With an empty horizon, both extra quantities are `0` and both needed-by days are `null`, even when opening is below safety stock (EC-CLK-07, EC-CLK-07a, EC-CLK-16).
- A required quantity is greater than 0 exactly when its needed-by day is non-null.
- `S(d) = demand × d − opening − R(d)`; `K(d) = demand × d + safety_stock − opening − R(d)` (spec §8.2).

### 5.6 Errors

| Condition | Result | Source |
|-----------|--------|--------|
| Negative or non-integer quantity | `FIELD_INVALID` (422 at the boundary) | FR-CLK-02, EC-CLK-09 |
| Receipt day < 1 | `FIELD_INVALID` | FR-CLK-02 |
| Arrival day < 1, `"unknown"`, or missing | Contract violation (callers must not do this) | Spec §8.1 |

### 5.7 Example: insulin regression fixture

Golden values from `CLAUDE.md` §9.1, unchanged.

```json
{
  "request": {"opening_inventory": 4200, "daily_demand": 420, "safety_stock": 840, "arrival_day": 12, "receipts": []},
  "result": {
    "horizon": {"first_day": 1, "last_day": 11, "empty": false},
    "days_of_cover": 10,
    "breach_day": 9,
    "stockout_day": 11,
    "last_fully_covered_day": 10,
    "uncovered_days": 1,
    "total_unmet_demand": 420,
    "min_end_of_day_inventory": 0,
    "extra_to_avoid_stockout": {"quantity": 420, "needed_by_day": 11},
    "extra_to_maintain_safety_stock": {"quantity": 1260, "needed_by_day": 9},
    "prevents_stockout": false,
    "maintains_safety_stock": false
  }
}
```

In the real contract, each scalar above is wrapped in `TracedValue` (§1.3). It is shown unwrapped here for readability.

---

## 6. Recovery Planner (Recovery Option Engine)

### 6.1 Responsibility

Builds candidates from TTCE alternatives and supply options, evaluates each with the Stock-out Clock, and ranks them with the six keys in `CLAUDE.md` §5 (FR-REC-01 to FR-REC-07). It does **not** evaluate compliance or choose the recommendation.

### 6.2 Execution boundary

Pure library, called by the analyzer. It calls the Stock-out Clock as a pure function. No persistence or I/O.

### 6.3 Input `PlannerRequest`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `baseline_arrival` | `TracedValue[Day]` | Yes | `basis = "unknown"` makes supply options not evaluable (FR-TRN-05) |
| `opening_inventory`, `daily_demand`, `safety_stock` | `InputValue[InventoryUnits]` | Yes | |
| `scheduled_receipts` | `list[{day, quantity}]` | Yes; may be empty | Explicit empty list allowed (spec §10.4) |
| `transport_estimates` | `list[TransportEstimate]` | Yes; may be empty | From the TTCE |
| `supply_option_list` | `InputValue[list[str]]` | Yes; may be an explicit empty list | The declared option IDs; an empty list is itself a fact that a `no_candidates` result cites (D4, 2026-11-01) |
| `supply_options` | `list[SupplyOption]` | Yes; may be empty | From the user or the adapter only; exactly the declared list, in its order |

**`SupplyOption`** (FR-REC-01)

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `option_id` | `str` | Yes | |
| `option_type` | `OptionType` | Yes | |
| `quantity` | `InventoryUnits` | Yes | |
| `arrival_day` | `Day` | Yes | Start of day, like every receipt |
| `cost` | `Money \| "unknown"` | Yes | May be `"unknown"` (FR-REC-01) |
| `compliance` | `SupplyOptionCompliance` | Yes | D1, below |
| `ref`, `basis`, `source` | record-level | Yes | **D1 (owner decision 2026-11-01):** one record per option, a `fact` (user-entered or scenario input) or a `profile_parameter` (adapter); no new reference kind. Plain fields are read by RFC 6901 path into the record, like the TTCE records (batch 7B-4). Basis is never `assumption` or `derived`. |

**`SupplyOptionCompliance`** (D1, resolves P-25 and C-05): `supplier {supplier_id, qualified}`, `carrier {carrier_id, qualified}`, `source_site {site_id, gdp_authorized}` (stock transfer only), `receiving_site {site_id, gdp_authorized}`, one `tcu {tcu_id, product_min_c, product_max_c, ambient_min_c, ambient_max_c, validated_duration_hours, monitoring}`, `expected_ambient_min_c`, `expected_ambient_max_c`, `declared_tcu_usage_hours`, `excursions` (a list, possibly empty, never unknown), `released`, `batch_traceable`. Any other value may be `null`; its rule then fails with `insufficient_data`. One movement only (one carrier, one TCU); multi-leg supply moves are not modelled. Qualification comes from the record flag, as C-03 does for carriers. TEMP-01, TEMP-03, TEMP-04, and TRANSIT-01 read the TCU; TEMP-02 and TEMP-04 the excursions; PARTNER-01 the carrier and the supplier; PARTNER-02 the sites; STATUS-01 `released`; TRACE-01 `batch_traceable`.

**Applicability (D2, 2026-11-01):** a supplier is read for `alternate_supplier` and `expedite` options (null gives `insufficient_data`) and is absent for `stock_transfer`; a stock transfer's transferring site is checked under PARTNER-02 and its PARTNER-01 checks the carrier only. All nine rules still apply (P-30).

### 6.4 Output `PlannerResult`

| Field | Type | Notes |
|-------|------|-------|
| `status` † | `Literal["candidates_present", "no_candidates"]` | `no_candidates` is not an error (FR-REC-06) |
| `candidates` | `dict[Key, CandidateEvaluation]` | All candidates, including unranked ones, keyed by `candidate_id` (L-1, owner decisions 2026-10-31). Presentation order: `candidate_id` by code point, or, in the ranked view, `rank` and then unranked candidates by `candidate_id` (PO-1) |
| `cost_comparability` | `{comparable: bool, currencies: list[CurrencyCode], note: str \| None}` | If more than one currency: `comparable = false`, cost treated as unknown for ranking, and the note "costs not comparable: multiple currencies; no conversion in MVP" (spec §9.4, FR-REC-07) |

**`CandidateEvaluation`**

| Field | Type | Notes |
|-------|------|-------|
| `candidate_id` | `str` | How candidate IDs are formed is not defined: **P-26** (recommended: `profile_id` for transport alternatives, `option_id` for supply options, matching the fixtures' `ALT-AIR` and `OPT-A`) |
| `candidate_kind` | `CandidateKind` | |
| `source_ref` | `{profile_id: str} \| {option_id: str}` | |
| `is_current_plan` | `bool` | True for the current-plan transport alternative. It is ranked like any other candidate (TF-1 ranks `ALT-SUEZ` 5th). |
| `evaluable` | `bool` | False for `transit_unknown`, `unavailable`, `excluded`, or supply options when *A* is unknown |
| `not_ranked_reason` | `str \| None` | Required when `evaluable = false` |
| `arrival_day` | `TracedValue[Day]` | The alternative's *A*, or the supply option's arrival |
| `inventory_impact` | `InventoryImpact \| UnknownInventoryImpact` | Transport alternative: Clock with its own *A*. Supply option: Clock with baseline *A* plus the option as a receipt (FR-REC-02). |
| `prevents_stockout`, `maintains_safety_stock` | `bool \| None` | `null` when not evaluable |
| `resulting_breach_day`, `resulting_stockout_day` | `TracedValue[Day]` | |
| `resulting_total_unmet_demand` | `TracedValue[InventoryUnits]` | |
| `cost` | `TracedValue[Money]` | |
| `ranking_key_values` † | `{k1_prevents_stockout: bool, k2_maintains_safety_stock: bool, k3_total_unmet: int, k4_arrival_day: int, k5_cost: int \| "unknown", k6_candidate_id: str} \| None` | Recorded for traceability (FR-TRC-02) |
| `rank` | `int \| None` | 1-based; `null` when not ranked. Traced by `REC-RANK-07` for every candidate, `null` included (R-1) |

### 6.5 Ranking contract (unchanged)

Order by, in sequence (FR-REC-04, `CLAUDE.md` §5):

1. `prevents_stockout = true` first;
2. `maintains_safety_stock = true` first;
3. lower `resulting_total_unmet_demand`;
4. earlier `arrival_day`;
5. lower cost; `unknown` cost after every known cost; all costs treated as unknown when not comparable (spec §9.4);
6. `candidate_id` ascending, by Unicode code point (P-27, owner-confirmed 2026-10-31).

Rule IDs `REC-RANK-01` to `REC-RANK-06` name these six keys in order, and `REC-SELECT-01` names the recommendation rule, all with version `recovery-planner-v1` (spec §10.7; C-11 resolved).

Ranking happens before compliance and never removes a candidate. Candidates that cannot be evaluated are listed with `rank = null` (FR-REC-05).

**`REC-RANK-07`, rank assignment** (R-1, owner decisions 2026-10-31; version `recovery-planner-v1`). It records every candidate's `rank`, in one of two branches:

- **Ranked:** an evaluable candidate gets its 1-based place in the lexicographic order of `REC-RANK-01` to `REC-RANK-06`. Its entry reads the six ranking-key values of every evaluable candidate.
- **Not ranked:** a candidate that cannot be evaluated gets `rank = null`. Its entry reads only the cause of non-evaluability (the unknown TT-09 entry, the mode-selection fact, or the unknown baseline arrival), and no other candidate's keys. No other rank changes.

A traced `null` (a registered rule was applied and its defined result is `null`, as here) differs from a placeholder (the rule that would produce the value was not applied): an unevaluable candidate's `ranking_key_values`, `resulting_*` values, and `inventory_impact` are placeholders (§8.3).

The planner's trace entries, ranking-key values included (FR-TRC-02), are in `Run.trace` (L-2).

**Contract-facing path (M7 batch 7B-5; supply options added by D1, D4 in the M7 closeout).** Implemented in `app/models/recovery.py`, `app/recovery/trace.py`, and `app/recovery/boundary.py`:

- **Inputs.** `scheduled_receipts` are `ClockReceipt`s, so each day and quantity has its own reference (C-10). Supply options are D1 records declared by `supply_option_list` (D4). A supply option runs the Clock at the current plan's *A*, read exactly as the baseline Clock reads it, plus the option as a receipt; its arrival and cost echo its record, and its key values read the record by path. With *A* unknown it cannot be evaluated, and its placeholders cite that read (FR-TRN-05). With no candidates the result is `no_candidates` with `cost_comparability = null` and no trace entry (D4). The kernel reads each contract `TransportEstimate` through a view of the fields it uses.
- **Evaluable candidates.** The inventory impact is the Stock-out Clock's (CLK-01 to CLK-08) under the candidate's prefix, with the alternative's TT-09 arrival as *A*, read as a run output. The arrival, the cost, the flags, and the `resulting_*` values are aliases of the TTCE and Clock values.
- **Candidates that cannot be evaluated.** `inventory_impact` is an `UnknownInventoryImpact`, and the `resulting_*` values are placeholders, both naming the cause: unknown for unknown transit (the TT-09 output), not applicable for an excluded alternative (the exclusion's inputs). An excluded alternative's arrival and cost are its not-applicable placeholders.
- **REC-RANK-05** (`cost_comparability`) reads every candidate's evaluability and every evaluable candidate's cost total.
- **REC-RANK-01 to REC-RANK-06** read, in turn: the impact's `prevents_stockout`, `maintains_safety_stock`, and `total_unmet_demand`; the alternative's arrival; its cost total and the comparability; and the route profile's `profile_id` (from the TTCE request).
- **REC-RANK-07.** A ranked rank reads the six keys of every ranked candidate and records the order. An unranked rank reads only the cause and records `not_ranked_reason`.
- **Blocked.** With no candidates (TF-1 V14), cost comparability reads no data input, so the `PlannerResult` is refused (D-E2, §1.6). `REC-SELECT-01` is built in `app/recovery/selection.py` (batch 7B-6, §7.4).

### 6.6 Errors

| Condition | Result |
|-----------|--------|
| Duplicate `candidate_id` | Contract violation `PLANNER_DUPLICATE_CANDIDATE_ID` † (fail closed) |
| Invalid supply-option fields | Rejected earlier at intake or edit as `FIELD_INVALID` (422) |
| No candidates | Not an error: `status = "no_candidates"` |

### 6.7 Example: TF-1 V1 (two of five candidates)

```json
[
  {"candidate_id": "ALT-AIR", "candidate_kind": "transport_alternative", "rank": 1,
   "ranking_key_values": {"k1_prevents_stockout": true, "k2_maintains_safety_stock": true,
     "k3_total_unmet": 0, "k4_arrival_day": 5, "k5_cost": 1367500, "k6_candidate_id": "ALT-AIR"}},
  {"candidate_id": "ALT-SEAAIR", "candidate_kind": "transport_alternative", "rank": 2,
   "ranking_key_values": {"k1_prevents_stockout": false, "k2_maintains_safety_stock": false,
     "k3_total_unmet": 3000, "k4_arrival_day": 19, "k5_cost": 1060000, "k6_candidate_id": "ALT-SEAAIR"}}
]
```

---

## 7. Compliance Engine (GDP Compliance Filter)

### 7.1 Responsibility

Selects and loads the rule packs, then evaluates **all** rules for **every** candidate in every run. It returns individual rule results and overall compliance (FR-CMP-01 to FR-CMP-05, FR-GDP-01 to FR-GDP-07; `CLAUDE.md` §6).

### 7.2 Execution boundary

Pure (FR-GDP-07). Called by the orchestrator, never by an analyzer. The orchestrator loads the rule-pack config and passes it in. The same function is used for server-side re-evaluation at approval time, with the **current** config (FR-ORC-04, EC-ORC-09). No LLM input.

### 7.3 Input `ComplianceRequest`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `rule_pack_selection` | `list[{rule_pack_id, rule_pack_version}]` | Yes | From the analyzer run output |
| `rule_pack_config` | `RulePackConfig` | Yes | Versioned config: ID, version, applicability, rules, thresholds (FR-CMP-01, FR-GDP-05). File structure is **P-28**. |
| `candidates` | `list[ComplianceSubject]` | Yes | One per candidate, including unranked ones |
| `regulatory_profile` | `RegulatoryProfile` | Yes | |

**`ComplianceSubject`** (transport alternative): built by the orchestrator from the run outputs and reference data.

| Field | Type | Used by |
|-------|------|---------|
| `candidate_id` | `str` | — |
| `legs` | `list[{leg_index, tcu: Tcu \| None, carrier: Carrier, arrival_node: Node, handling_hours: InputValue[Hours], expected_ambient: {min_c: InputValue[TemperatureC], max_c: InputValue[TemperatureC]}}]` | TEMP-01, TEMP-03, TEMP-04, PARTNER-01, PARTNER-02 |
| `tcu_usage` | `list[{tcu_id, hours: TracedValue[Hours]}]` | TRANSIT-01 |
| `excursions` | `list[{scope: "shipment" \| {leg_index: int}, min_c, max_c, duration_hours}]` | TEMP-02, TEMP-04 (leg reference format **P-19**) |
| `shipment_released` | `InputValue[bool]` | STATUS-01 |
| `shipment_batch_traceable` | `InputValue[bool]` | TRACE-01 |

**Supply options** (D1, D2): `ComplianceRequest.supply_options: list[SupplyOption]`, each evaluated through an adapter view of a subject: its one movement is one leg (TCU, carrier, expected ambient), its TCU usage is the declared usage hours, its supplier is a party read by PARTNER-01, and its sites are read by PARTNER-02 regardless of handling hours. Each rule's trace entry reads the record's `/compliance/...` paths it checks.

Expected ambient per leg comes from the climate profile for the selected season, or a user override (spec §10.8). Season values: **P-02**.

### 7.4 Output `ComplianceResult`

| Field | Type | Notes |
|-------|------|-------|
| `candidate_id` | `str` | |
| `rule_results` | `dict[Key, RuleResult]` | All nine, every time (FR-GDP-02), keyed by `rule_id`; each traced by its GDP rule. Presentation order: the pack's declared rule order (PO-1) |
| `compliant` | `bool` | True only if every applicable rule passes (FR-GDP-03). Traced by `CMP-AGG-01`, version `compliance_engine_version` (G-1, G-1v, owner decisions 2026-10-31), which reads the rule results; `REC-SELECT-01` reads this value |
| `compliance_status` † | `Literal["compliant", "non_compliant", "not_evaluated_user_declared"]` | The third value is **Should** only (FR-CMP-04) |
| `rule_pack_id`, `rule_pack_version`, `rule_set_version` | `str` | FR-GDP-05. Distinct: the rule-definitions version and the threshold-config version (C-09, owner decision 2026-10-31) |

**`RuleResult`**: `{rule_id: str, passed: bool, reason: str}` (FR-GDP-02). The reason `insufficient_data` is mandatory for missing inputs (FR-GDP-04). Other reasons are free text; a reason-code vocabulary is **P-29**.

**Contract-facing path (M7 batch 7B-6): transport subjects only.** Implemented in `app/models/compliance.py`, `app/compliance/trace.py`, `app/compliance/boundary.py`, and `app/compliance/rules.py`:

- **Inputs** (same design as the TTCE request, owner-confirmed in batch 7B-4):
  - the route profile, TCUs, carriers, and nodes are records with one record-level `ref`, `basis`, and `source`;
  - handling hours, expected ambient, the declared excursions (one list-valued input), the shipment flags, and the regulatory profile are `InputValue`s; "unknown" becomes the kernel's missing value, so the rule fails with `insufficient_data`;
  - `tcu_usage` holds the TTCE's TT-10 `TracedValue`s, keyed by TCU. Any unknown or placeholder value makes the usage unknown, so GDP-TRANSIT-01 fails with `insufficient_data` (FR-GDP-04);
  - a subject must match its route profile leg for leg: TCU, carrier, and arrival node.
- **Per-rule inputs.** Each GDP rule result lists the data its rule reads (see the `compliance/trace.py` docstring): the TCU, carrier, or node links of each leg through the route profile; the record fields compared; the leg values; the excursions; the flags; and the TT-10 usage, read as run outputs, or a placeholder's cause. An alternative with no legs reads the profile's empty leg list.
- **Thresholds** are `config` inputs with `id` = the pack's `rule_set_version`, the threshold's path (for example `/thresholds/product_min_c`), and the exact value read (C-09). For `gdp_cold_chain_demo` v2 only, their basis is `assumption`: the thresholds are illustrative model assumptions, not verified regulatory requirements (owner decision 2026-10-31). Another pack's thresholds are refused until the owner approves a basis; this is not a convention. Config is excluded from source propagation.
- **Versions.** GDP entries carry `rule_pack_version`. `CMP-AGG-01` (version `compliance-engine-v1`) reads every rule result and the regulatory profile, and records the failing rules.
- **REC-SELECT-01** (`app/recovery/selection.py`) reads every candidate's rank and, in rank order, the `compliant` of each ranked candidate up to and including the one selected; an unranked candidate is never read. A `null` recommendation is a traced null.
- **Supply-option subjects** wait on P-25 and C-05.

### 7.5 Rule set: `gdp_cold_chain_demo` v2 (unchanged)

| Rule | Transport alternative passes when | Missing input |
|------|----------------------------------|---------------|
| `GDP-TEMP-01` | Every leg has a TCU whose validated product range lies within 2–8 °C (boundaries inclusive, EC-GDP-03) | Fail, `insufficient_data` |
| `GDP-TEMP-02` | No declared excursion (shipment-level or on any leg) has `min_c ≤ 0` | — |
| `GDP-TEMP-03` | Every TCU has `monitoring = true` | Fail, `insufficient_data` |
| `GDP-TEMP-04` | Every leg's expected ambient range lies within its TCU's validated ambient range (limits inclusive, EC-GDP-05), **and** no declared excursion is outside 2–8 °C | Fail, `insufficient_data` |
| `GDP-PARTNER-01` | Every carrier is qualified. Supply options: supplier and carrier (`CLAUDE.md` §6). Source of qualification: **C-03**. | Fail, `insufficient_data` |
| `GDP-PARTNER-02` | Every node with handling hours > 0 is `gdp_authorized`. Supply options: receiving or transferring site. | Fail, `insufficient_data` |
| `GDP-TRANSIT-01` | Every TCU's usage hours (TT-10) ≤ its `validated_duration_hours`. Supply options: declared transit attributes. | Unknown usage → fail, `insufficient_data` (EC-TTC-20) |
| `GDP-STATUS-01` | Stock is released | Fail, `insufficient_data` |
| `GDP-TRACE-01` | Batch traceability is maintained | Fail, `insufficient_data` |

An excursion with `min_c = 0` fails both TEMP-02 and TEMP-04 (EC-GDP-06). Which rules are "applicable" is not defined: **P-30** (recommended: all nine always apply for `gdp_cold_chain`).

### 7.6 Errors and failure behavior

| Condition | Result | Source |
|-----------|--------|--------|
| Required pack missing or invalid | `RULE_PACK_UNAVAILABLE` †. No candidate is compliant. The orchestrator stops before `COMPLIANCE_CHECKED`, or rejects the run, and audits. | FR-CMP-02, EC-GDP-04 |
| Any attempt to disable, skip, or override rules | Impossible by contract: no such input exists | FR-CMP-03, FR-GDP-06 |

### 7.7 Example: insulin OPT-B

```json
{
  "candidate_id": "OPT-B",
  "compliant": false,
  "compliance_status": "non_compliant",
  "rule_pack_id": "gdp_cold_chain_demo", "rule_pack_version": "v2",
  "rule_results": [
    {"rule_id": "GDP-TEMP-01", "passed": true, "reason": "…"},
    {"rule_id": "GDP-PARTNER-01", "passed": false, "reason": "Supplier not on qualified list"}
  ]
}
```

The real result lists all nine rules. Only `GDP-PARTNER-01` fails for OPT-B (AC-03).

---

## 8. Simulation Workspace

### 8.1 Responsibility

Variant rules, input-override validation, effective-input resolution, `changed_outputs`, comparison, and reset. The run model is defined here (FR-WS-01 to FR-WS-17; spec §6.6, §7.5).

### 8.2 Execution boundary

Pure logic, called by the orchestrator. The orchestrator persists variants and runs, holds the per-variant lock that serializes runs (spec §6.6), and executes the pipeline. Replay is **Should** (FR-WS-08). Run-history navigation is **Deferred** (FR-WS-17) and has no contract here.

### 8.3 Records

**`Workspace`** (spec §7.5): `{workspace_id: ClientScenarioKey, scenario_id: ClientScenarioKey, baseline_variant_id: Id, variant_ids: list[Id] (≤ 10), decision_variant_id: Id}`. `workspace_id` equals `scenario_id` (P-31, resolved 2026-11-01). Implemented in `app/models/workspace.py` and `app/workspace/variants.py` (M8).

**`Variant`** (spec §7.5): `{variant_id: Id, name: str, parent_variant_id: Id | None, input_overrides: list[Fact], created_by: Id, locked: bool, is_baseline †: bool}`. The baseline is immutable. Overrides use `extraction_method = "workspace_edit"`.

**`Run`** (spec §7.5)

| Field | Type | Notes |
|-------|------|-------|
| `run_id` | `Id` | |
| `variant_id` | `Id` | |
| `sequence` | `int` | Unique per variant, increasing |
| `effective_input_snapshot` | `EffectiveInputs` | All inputs with bases and references: `{facts: list[Fact], unknown_inputs: list[str]}`, one active, confirmed, mapped fact per input name in name order, and the inputs answered "unknown" (M8 batch 8B, `app/models/workspace.py`) |
| `versions` | `VersionSet` | |
| `outputs` | `RunOutputs` | Below |
| `trace` | `list[TraceEntry]` | |
| `dossier` | `Dossier` | Required: every run builds and validates one (C-02, resolved by D5, 2026-11-01) |
| `dossier_version` | `str` | SHA-256 (§10) |
| `changed_outputs` | `list[JsonPointer]` | Relative to the variant's previous run; RFC 6901 pointers into the run's outputs (P-07). **Semantics (owner decision 2026-11-01, AC-29):** the catalogued positions whose value differs, compared on value, null meaning, and unit (a rule result on `passed`); provenance-only differences are not changes; rank positions are "the ranking"; `"/dossier_version"` is listed when the dossier changed. `app/workspace/changes.py`. |
| `source` | `Source` | Propagated over the run's outputs (baseline impact, candidates, compliance results); checked on the record |
| `created_by` | `Id` | |
| `created_at` | `UtcTimestamp` | |
| `replay_of` | `Id \| None` | **Should** |

**`RunOutputs`** †: `{derived_inputs: dict[Key, TracedValue], analyzer_output: AnalyzerRunOutput, compliance_results: dict[Key, ComplianceResult], recommended_candidate_id: Key | None, recommendation_rule: "highest_ranked_compliant"}`. `derived_inputs` holds each active derived fact's value, keyed by input name (one active derived fact per name), traced by `SEN-DER-01` at `/derived_inputs/<name>`; it is empty when no fact is derived (owner decision 2026-10-31). Implemented as `app/models/run_outputs.py::RunOutputs` (M8 batch 8A): every candidate has exactly one compliance result, keyed by its own ID and from the selected pack; the recommendation is a candidate or `null`. Without a route plan, `baseline_arrival` taken from a derived fact is an alias of its `derived_inputs` position. `recommended_candidate_id` is traced by `REC-SELECT-01`, `null` included; when non-null it is the highest-ranked candidate whose `compliant` is true.

**Run-output layout and trace coverage** (owner decisions 2026-10-31: L-1, L-2, N-1, PO-1, T-1 to T-4c, Q-1, CID-1, SUP-1, AC-1). Implemented in `app/models/output_layout.py`, `app/traces/builder.py`, and `app/traces/positions.py`.

1. **One trace.** `Run.trace` is the only trace collection; engine results carry none.
2. **Keyed or ordered.** Collections whose membership depends on the inputs are objects keyed by the member's own ID: alternatives, candidates, compliance results, rule results, TCU usage, unavailable modes, and leg adjustments (by rule, then cause). Each key equals the member's ID and is non-empty. Sequences fixed by reference data or the horizon are arrays with 0-based indices: legs, projection rows, and cost items. Array pointers are used only where indices stay stable under edits apart from members added or removed at the end.
3. **Presentation order** is defined explicitly, never by JSON serialization or insertion order: alternatives, candidates, compliance results, and unavailable modes by ID in code-point order (P-21, P-27); the ranked view by `rank`, then unranked candidates by ID; rule results in the selected pack's declared order; TCUs by the first leg that uses them; adjustments by `sequence`.
4. **Position classes.** Every run-output position that holds a value is exactly one of:
   - **traced:** produced by the trace entry whose `output_ref` is this position; a traced `TracedValue` carries that entry's `trace_id`, `source`, and inputs;
   - **alias:** an exact copy of a traced position, with that position's `trace_id`; one hop only (for example a candidate's `arrival_day` and `cost`, its `resulting_*` values, `baseline_arrival` from the TTCE);
   - **direct input echo:** a direct input value with `trace_id = null` and exactly one fact, quote, profile-parameter, or evidence input with no rule (for example `baseline_arrival` from a fact, or a `travel_hours` not derived by TT-00); no calculation trace is invented;
   - **intermediate value:** equal to a named intermediate value of one entry (for example a leg's `start_hour`);
   - **placeholder:** a value never computed, because something it needs is unknown or not applicable: `basis = "unknown"` with a reason, or `null_meaning = "not_applicable"`; `trace_id = null`; at least one input naming the cause, failing closed otherwise (D-E2 open). A `run_output` reference never targets a placeholder; a rule that needs one references its cause.

   Everything else is metadata (IDs, statuses, reasons, notes, constants, versions). A traced `null` (a rule was applied and its defined result is `null`, such as `rank` for an unevaluable candidate or a `null` recommendation) has an entry; a placeholder does not.
5. **Coverage (FR-TRC-04, AC-1).** Run validation fails if a traced position lacks its entry, if an entry's `output_ref` is not a catalogued traced position, or if an alias, echo, intermediate value, or placeholder breaks its rule. "Every number in the dossier resolves to a trace entry" (AC-43) applies to calculated numbers; a number that repeats a direct input resolves to that input's fact, quote, or profile reference.
6. **Candidate IDs (CID-1).** Within a run, candidate IDs are unique across transport alternatives and supply options. They are derived as `profile_id` or `option_id` (P-26, approved). A supply option whose `option_id` equals a route profile ID of the scenario is refused when it enters (`CANDIDATE_ID_CONFLICT`, 422, §12); a conflict from adapter data is `PLANNER_DUPLICATE_CANDIDATE_ID` (fail closed). A reloaded `RunOutputs` document is parsed with duplicate JSON keys rejected.
7. **Supply options (D1, D2, D4; SUP-1 lifted 2026-11-01).** A supply option is a candidate keyed by its option ID; its arrival and cost are echoes of its record, its `resulting_*` values aliases of its own Clock run. Compliance evaluates it through an adapter view of the same nine rules. `compliance_results` keys equal the candidate keys. **Open:** an adapter (`profile_parameter`) option's values have no `ClaimReferences` kind, so its dossier claims are blocked (`DossierBlocked`) until the owner decides how they are cited; fact-record options are claimed normally.
8. **Dependent outputs (D-1).** A control's `dependent_outputs` lists rule IDs, and literal pointers only for positions without keys. For a run, they expand to every entry with a listed rule (scoped to the control's element where it has one), then every entry that reads one of those outputs, transitively, then every alias of any of them, plus the literal pointers; sorted by code point without duplicates.

### 8.4 Operations

| Operation | Input | Output | Notes |
|-----------|-------|--------|-------|
| `create_workspace` | Confirmed scenario facts | `Workspace`, baseline `Variant` | FR-WS-01 |
| `create_variant` | `{workspace, source_variant_id, name}` | `Variant` or error | Copy of the baseline or another variant. More than 10 → `VARIANT_LIMIT_EXCEEDED` (422). FR-WS-02. |
| `validate_edits` | `{variant, edits: list[InputEdit], evaluated_controls, reference_data, input_schema, decision_state}` | `{effective_inputs: EffectiveInputs} \| {errors: list[ContractError]}` | Rules below |
| `resolve_effective_inputs` | Baseline facts, overrides, evidence statuses | `EffectiveInputs` | Basis computed by the Evidence Manager (§9) |
| `compute_changed_outputs` | Previous `RunOutputs`, new `RunOutputs` | `list[str]` | FR-WS-09 |
| `reset_variant` | `{variant}` | Variant with empty overrides | FR-WS-06 |
| `compare` | `list[Run]` (2–4) | `ComparisonView` | FR-WS-07 |
| `replay` (**Should**) | Stored `Run`, current versions | `ReplayReport` | FR-WS-08 |

**`InputEdit`** †: `{input_name: str, value: JSON | "unknown", unit: str | None, as_assumption: bool, rationale: str | None, evidence_ids: list[Id]}`. Whether edits address input names or control IDs is **P-32** (recommended: input names, checked against the catalog's `sets`).

### 8.5 Validation rules for `validate_edits`

| Rule | Error | Source |
|------|-------|--------|
| Edit targets an input not in an **enabled** control's `sets` | `CONTROL_DISABLED` (422) with the disabled reason | FR-WS-12 |
| Edit targets an unsupported or deferred control (tariff, exchange rates) | `CONTROL_UNSUPPORTED` (422); never stored | FR-WS-11, EC-WS-02 |
| Required input set to `"unknown"` | `REQUIRED_INPUT_UNKNOWN` (422) | FR-WS-13, EC-WS-03 |
| Capacity restriction on an element without a capacity-delay table | `DELAY_TABLE_MISSING` (422) | FR-TTC-05, EC-TTC-12 |
| Weather condition on an element with **no** weather-delay table | `DELAY_TABLE_MISSING` (422) | FR-TTC-05, EC-TTC-12a |
| Weather condition on an element whose table lacks the (mode, condition) entry | **Accepted**; the TTCE reports "not modelled" | FR-TTC-05, EC-TTC-13 |
| Assumption without rationale | `ASSUMPTION_RATIONALE_REQUIRED` (422) | FR-WS-03, FR-SEN-10 |
| Type, range, or unit error | `FIELD_INVALID` (422) | FR-WS-05 |
| Edit to the decision variant after `APPROVED` | `VARIANT_LOCKED` (409) | FR-WS-15, EC-WS-11 |
| Edit to the baseline variant | `VARIANT_LOCKED` (409) (P-33, resolved 2026-11-01) | Spec §7.5 |
| Edit that leaves the current plan's own route profile deselected or excluded | `FIELD_INVALID` (422) naming the conflict (owner decision 2026-11-01) | EC-WS-13 by analogy |
| A list member without its fields; a candidate option whose ID repeats another candidate's | `FIELD_INVALID`; `CANDIDATE_ID_CONFLICT` (422) | FR-WS-05, CID-1 |
| Origin or destination change that leaves the current plan's profile not serving the pair, with no replacement | `FIELD_INVALID` (422) naming the conflict | EC-WS-13 |
| Edit whose resulting dossier fails validation | `DOSSIER_INVALID` †; variant rolled back | FR-WS-14 |

On any error, the variant and its current run are unchanged (FR-WS-05). An analyzer that cannot map the inputs (`RunInputsInvalid`, `TransportRunError`) is reported as `FIELD_INVALID`. Implemented in `app/workspace/edits.py` (M8): `resolve_effective_inputs` also re-derives a derived input whose operand an override changed (FR-SEN-11), as the interpreter does. The control catalog is `app/analyzers/transport_disruption/controls.py` (spec §10.9; enabled per scenario and, for capacity and weather, per element). **Open:** `Workspace`, `Variant`, and `ComparisonView` carry no `source` yet (§1.6 lists them; they have no data lineage, and the owner has not classified them as workflow-only records); `Dossier` likewise.

### 8.6 `ComparisonView` (FR-WS-07)

| Field | Type |
|-------|------|
| `variant_ids` | `list[Id]` (2–4) |
| `input_differences` | `list[{input_name, values_by_variant: dict[Id, JSON]}]` |
| `candidates` | `list[{candidate_id, by_variant: dict[Id, {arrival_day, transit_hours, cost, compliant, rank, status}]}]` |
| `inventory_metrics` | `dict[Id, InventoryImpact \| UnknownInventoryImpact]` |
| `recommendation` | `dict[Id, str \| None]` |
| `dossier_version` | `dict[Id, str]` |

A request outside 2–4 variants returns `FIELD_INVALID` (422) (Recommended; the spec gives only the range).

### 8.7 `ReplayReport` (Should)

`{run_id: Id, identical: bool, differing_outputs: list[str], version_differences: list[{component: str, stored: str, current: str}]}`. The original run is never modified (FR-WS-08).

---

## 9. Evidence Manager

### 9.1 Responsibility

Validates evidence records, enforces immutability and supersession, validates verification requests and links, and computes the basis of linked facts and inputs (spec §7.4, FR-EVD-01 to FR-EVD-08).

### 9.2 Execution boundary

Pure, called by the orchestrator. It never creates evidence on its own (FR-EVD-08). LLM summaries (Optional, FR-LLM-07) are produced outside this component and never create evidence, claims, or verification status. The orchestrator persists records and triggers the re-run required by FR-EVD-07.

### 9.3 Input `EvidenceInput` and output `EvidenceRecord`

**`EvidenceInput`**: client-submitted, through `POST /scenarios/{id}/evidence` (FR-API-04) or `ScenarioInput.evidence` (spec §7.2). It contains only fields a client may set.

| Field | Type | Required | Rule |
|-------|------|----------|------|
| `source_type` | `EvidenceSourceType` | Yes | `sap_system` is future-only. Whether a client may submit `simulated_fixture` is **P-48**. |
| `source_reference` | `str` | Yes | Non-empty |
| `locator` | `str \| None` | Where available | |
| `locator_unavailable_reason` | `str \| None` | Required if `locator` is `null` | FR-EVD-02 |
| `published_at`, `observed_at`, `retrieved_at` | `UtcTimestamp \| None` | Where available or applicable | Never defaulted (EC-EVD-03). `retrieved_at` is required "for web sources". How a web source is identified is **P-34**. |
| `claims` | `list[{statement: str, field: str \| None, value: JSON \| None, unit: str \| None}]` | At least one | |
| `excerpt` | `str \| None` | Optional | "Short"; the length limit is **P-35** |
| `limitations` | `str` | Yes, non-empty | FR-EVD-02 |
| `supersedes` | `Id \| None` | Optional | Must reference an existing record |

**`EvidenceRecord`**: the stored and returned record. It contains every `EvidenceInput` field plus these **server-generated** fields, which a client can never set:

| Field | Type | Set by | Rule |
|-------|------|--------|------|
| `evidence_id` | `Id` | Server | |
| `verification_status` | `VerificationStatus` | Server | `simulated` for adapter-supplied records; `unverified` for client submissions at creation (spec §7.4) |
| `verified_by`, `verified_at` | `Id \| None`, `UtcTimestamp \| None` | Server, on verification | From the session and the injected clock (FR-EVD-04) |
| `recorded_by` | `str` | Server | Session user ID for client submissions; for adapter-supplied records the adapter component name (Recommended) |
| `recorded_at` | `UtcTimestamp` | Server | Injected clock |
| `source` | `Source` | Server | `user_input` for client submissions; `simulated` for simulated-adapter records (spec §7.1) |

Whether a request that includes any server-generated field is rejected (422) or has those fields ignored is **P-47**. Either way, server-generated values are never taken from the client.

How verification is stored without mutating an immutable record is architecture ADR-31 (**P-36**). The contract exposes the effective `verification_status`, `verified_by`, and `verified_at` either way.

### 9.4 Operations

| Operation | Input | Output | Errors |
|-----------|-------|--------|--------|
| `validate_new` | `EvidenceInput`, server context (`actor_id`, `now`, origin `client` or `adapter` †), existing IDs | `EvidenceRecord` with server-generated fields set | `FIELD_INVALID` (422) for missing `limitations`, missing locator without reason, no claims, or an unknown `supersedes` |
| `validate_verification` | Record, `actor_id`, `now` | Verification event | `EVIDENCE_SIMULATED_NOT_VERIFIABLE` † for simulated records (status code **P-37**). **Should:** verifier must differ from recorder (FR-EVD-05). |
| `validate_links` | `list[Id]`, known evidence IDs | OK or error | Unknown ID → `UNKNOWN_EVIDENCE` † (422, FR-EVD-06, EC-EVD-04) |
| `compute_basis` | Linked records' effective statuses | `Basis` | — |

### 9.5 Basis determination (FR-EVD-06)

| Linked evidence | Resulting basis |
|-----------------|-----------------|
| At least one `human_verified` record supporting the value | `verified_evidence` |
| Only `unverified` records | `unverified_evidence` |
| No evidence | The basis of the value itself is unchanged, e.g., `user_provided` |
| Only `simulated` records | **Not specified: P-38** |
| Superseded records | The dossier references the current record; both remain in history (EC-EVD-06). Whether a superseded record still counts toward basis is **P-39**. |

---

## 10. Dossier Builder and Validator

### 10.1 Responsibility

Builds the ten-section dossier, validates every material claim, and computes `dossier_version` (spec §7.7, FR-DOS-01 to FR-DOS-10, FR-TRC-04).

### 10.2 Execution boundary

Pure, called by the orchestrator after compliance evaluation and recommendation selection. It never calls the analyzer or the Compliance Engine. Optional LLM narrative is generated elsewhere, validated (FR-LLM-08), and is never part of the hashed content (Recommended).

### 10.3 Input `DossierRequest`

| Field | Type | Required |
|-------|------|----------|
| `scenario` | `Scenario` | Yes |
| `run_id`, `variant_id` | `Id` | Yes |
| `analyzer_output` | `AnalyzerRunOutput` | Yes |
| `analyzer_claims` | `list[MaterialClaim]` | Yes (from `dossier_content`, sections 3 and 4) |
| `compliance_results` | `list[ComplianceResult]` | Yes |
| `recommended_candidate_id` | `str \| None` | Yes |
| `evidence_records` | `list[EvidenceRecord]` | Yes; may be empty |
| `trace` | `list[TraceEntry]` | Yes |
| `versions` | `VersionSet` | Yes |
| `required_acknowledgements` | `list[str]` | Yes; may be empty (`acknowledge_no_rule_pack` only under FR-CMP-04, **Should**) |
| `audit_history` | `list[AuditEntry]` | Yes, for section 10. Excluded from the hash (C-01, approved: architecture ADR-09B) |
| `now` | `UtcTimestamp` | Yes |

**M7 form (owner decision 2026-10-31, "component outputs").** Until M8 builds `AnalyzerRunOutput` and M9 the `Scenario` record and the audit log, `DossierRequest` (`app/models/dossier_document.py`) carries the contract outputs that exist instead of `scenario`, `analyzer_output`, and `audit_history`:

| Field | Type | Notes |
|-------|------|-------|
| `scenario_type`, `scenario_subtype` | `ScenarioType`, `ScenarioSubtype \| None` | The declared type (section 1) |
| `scenario_facts` | `list[Fact]` | The scenario's active facts (section 1) |
| `transport_estimates` | `TtceResult \| None` | `null` without a route plan (FR-TRN-09) |
| `transport_section_note` | `str \| None` | Given exactly when `transport_estimates` is `null` |
| `baseline_arrival` | `TracedValue` | The current plan's *A* |
| `baseline_impact` | `InventoryImpact \| UnknownInventoryImpact` | Section 3 |
| `recovery` | `PlannerResult` | Transport candidates only; supply options wait on P-25 / C-05 |
| `compliance_results` | `dict[Key, ComplianceResult]` | Keys equal the Planner's candidate keys (FR-GDP-02) |

`analyzer_claims` come from the analyzer's dossier content (`app/analyzers/transport_disruption/dossier.py::transport_dossier_claims`) and must be in sections 3 and 4. **Section 10 (D6, 2026-11-01):** `audit_history: list[AuditEntry] | None` (§11.7, `app/models/audit.py`). Section 10 is rendered from the decision's entries when the dossier is read (`app/dossier/builder.py::with_audit_history`), never frozen at run time: one row per entry (audit ID, timestamp, actor, action, previous and new state, variant, run, dossier version, source), no claims. Every entry has the decision's ID and `audit_id` strictly increases; otherwise it is refused. `null` means no audit log exists yet ("Not available"). It is outside the hash, so `dossier_version` never changes. The P-44 action vocabulary does not block it.

### 10.4 Output `Dossier`

| Field | Type | Notes |
|-------|------|-------|
| `sections` | Ten ordered sections, as in spec §7.7 | Each is `{number: 1..10, title: str, available: bool, not_available_reason: str \| None, claims: list[MaterialClaim], content: JSON}` |
| `dossier_version` | `str` | SHA-256 hex of the canonical JSON of the hash projection. Canonical form: architecture ADR-09A. Scope: sections 1–9 and the model and dataset versions (C-01, approved: ADR-09B). |
| `versions` | `VersionSet` | |
| `recommended_candidate_id` | `str \| None` | |
| `approvable_candidate_ids` | `list[str]` | Compliant candidates (section 9) |
| `required_role` | `Literal["approver"]` | Section 9 |
| `simulated_notice` | `bool` | True when any data is simulated |
| `run_id`, `variant_id`, `generated_at` | `Id`, `Id`, `UtcTimestamp` | Excluded from the hash (C-01, approved: ADR-09B). LLM narrative and `dossier_version` itself are also excluded. |

**Section content (M7).** A section's `content` holds labels, IDs, statuses, and pointers; every number is a material claim. An unavailable section has a reason and no claims. Section 1 claims numeric facts (one claim per scheduled receipt's day and quantity) and lists other facts by value; section 3 claims the baseline arrival and every impact metric, or one "Unknown" claim naming the cause; section 4 claims each alternative's transit, arrival day and hour, cost total, and applied cost lines, and each candidate's unmet demand, stock-out and breach days, and rank (not-applicable values are shown by status, not claimed; aliases are claimed once at the value they repeat); section 5 claims every rule result and the `compliant` aggregate for every candidate; section 6 claims the recommendation's rank, arrival, unmet demand, compliance, and cost with a template rationale, or a traced `null` recommendation; section 7 claims each other candidate's rank and says why it was not chosen (not ranked, not compliant, or the deciding ranking key).

**Claim IDs (owner decision 2026-10-31).** `claim_id` = `cl-` plus the first 32 hex digits of SHA-256 of the UTF-8 string `"{section}|{key}"` (`claim_id_for`), where the key is stable per claim (for example `ALT-AIR/arrival_day`). Claims sit in the hashed sections, so identical runs must give identical IDs (AC-39). Like trace IDs (T-1), claim IDs are deliberately derived from content: an approved exception to ADR-25.

Section 8 must list:

- every assumption (user and `model_convention`);
- unverified evidence and evidence limitations;
- unknown inputs and quote validity issues;
- model versions;
- the TTCE limitations (spec §9.7) and excluded cost items;
- a simulated-data notice when applicable (FR-DOS-06).

**`MaterialClaim`** †

| Field | Type | Required | Rule |
|-------|------|----------|------|
| `claim_id` | `Id` | Yes | |
| `section` | `int` (1, 3, 4, 5, 6, or 7) | Yes | Material claims are in sections 1 and 3–7 (spec §7.7) |
| `kind` | `ClaimKind` | Yes | Exactly the spec §7.7 list: `number`, `date`, `time`, `quantity`, `cost`, `duration`, `compliance_result`, `external_event_statement` (P-40 resolved) |
| `text` | `str` | Yes | Template-rendered |
| `value` | `TracedValue \| None` | Yes | When present, it fully represents the claim (rules below). |
| `basis` | `Basis` | Yes | Mandatory (FR-DOS-02) |
| `supporting_inputs` | `list[SupportingInput]` | Yes; may be empty | Required non-empty when `basis = "derived"` (FR-API-20: `supporting_inputs` for derived values on every claim; NFR-07; AC-11). It must be on the claim itself, because `value` may be `null`. `references` are ID lists and do **not** satisfy this requirement. FR-DOS-02 also requires a derived claim's `references.trace_ids` to be non-empty. When `value` is present, it equals `value.supporting_inputs` (P-51 resolved). |
| `source` | `Source` | Yes | Propagated (§1.6); equals `value.source` when `value` is present; never `trace_workflow` |
| `references` | `{fact_ids, evidence_ids, quote_ids, trace_ids: list[Id]}` | Yes | Must resolve. Derived claims must reference trace entries (FR-DOS-02). The complete transitive closure (rules below). Each list ascending by Unicode code point, without duplicates. At least one reference in total. |

**Claim provenance rules (P-51 and D-F, resolved by the owner, 2026-10-31):**

1. **One atomic material assertion per claim.** A statement with more than one is split into separate claims. Atomicity cannot be checked from text; the Dossier Builder guarantees it.
2. **Value present (it fully represents the claim):** `basis`, `source`, and `supporting_inputs` equal the value's (the same list, in the same order). If the value is unknown, the claim's basis is `unknown` and its text shows "Unknown" (FR-DOS-03).
3. **Value absent:** the claim keeps its own provenance; a derived claim needs non-empty `supporting_inputs` and `trace_ids`.
4. **Complete references:** `trace_ids` = the value's trace entry (if any) plus every trace entry reached from the claim's inputs and those entries' inputs through `run_output` references, transitively. `fact_ids`, `evidence_ids`, and `quote_ids` = every ID of those kinds among the inputs of the claim and of every entry in that closure. Each list is sorted by Unicode code point, without duplicates.
5. **Rejected:** a `run_output` reference that does not resolve, a `path` that differs from the resolved entry's `output_ref`, a reference to a missing trace entry, two trace entries with the same `trace_id` or the same `output_ref`, and a cycle among trace entries.

**`TraceEntry`** (FR-TRC-01)

| Field | Type | Required |
|-------|------|----------|
| `trace_id` | `TraceId` | Yes; equals `trace_id_for(output_ref)` (T-1, TID-1). Unique within one run's trace |
| `source` | `Source` | Yes; propagated from `inputs` (§1.6); never `trace_workflow` |
| `output_ref` | `JsonPointer` | Yes; RFC 6901 pointer into the run's outputs (P-07); unique within a run |
| `rule_id` | `str` | Yes: `TT-xx`, `TC-xx`, `TQ-xx`, `GDP-xx`, `CLK-01` to `CLK-08` (spec §8.3), `REC-RANK-01` to `REC-RANK-07` or `REC-SELECT-01` (spec §10.7), `CMP-AGG-01` (spec FR-GDP-03), or `SEN-DER-01` (spec FR-SEN-11) |
| `rule_version` | `str` | Yes: `ttce-time-v1` for TT rules, `ttce-cost-v1` for TC rules, `ttce-quote-v1` for TQ rules, `clock-v1` for CLK rules, `recovery-planner-v1` for REC rules, `compliance-engine-v1` for `CMP-AGG-01`, `sen-derivation-v1` for `SEN-DER-01`, and for GDP rules the selected pack's `rule_pack_version` (e.g. `v2`). A GDP entry lists the thresholds it applied as `config` inputs whose `id` is the pack's `rule_set_version`, so a threshold change shows in every affected entry; config is excluded from source propagation (C-09, owner decision 2026-10-31) |
| `inputs` | `list[SupportingInput]` | Yes; sorted by (`ref.kind`, `ref.id`, `ref.path`) in code-point order, without duplicates |
| `intermediate_values` | `dict[str, JSON]` | Yes; may be empty. JSON without floats at any depth; lists, never tuples |

**Building the trace** (owner decisions 2026-10-31: T-1, REG-1). `build_trace` turns trace mappers' drafts (`TraceDraft`: a trace entry without `trace_id` and `source`) into `Run.trace`, in draft order, which is a topological order. It refuses an unregistered rule or a version other than the registered one; a second producer of an `output_ref`, or a trace-ID collision; a `run_output` input whose `id` is not `trace_id_for(path)` or whose output was not produced by an earlier draft (so forward, self, and cyclic references cannot be built); and duplicate inputs. It propagates the source over the inputs (§1.6): a `run_output` input has its producer's source, `config` inputs are excluded, and every other input's source must be supplied, never assumed; an empty set fails closed (D-E2).

**Rule-version registry (REG-1).** Built once per run from the components' code constants (`RuleTable`s) and the selected rule pack, never from request content, environment variables, or LLM output. Every rule ID has exactly one owner (`ttce-time`, `ttce-cost`, `ttce-quote`, `clock`, `recovery-planner`, `compliance-engine`, `scenario-interpreter`, or the selected rule pack); each owner's version must equal the version the run records in `VersionSet`; exactly one rule pack is selected per run. GDP rules join the registry through the selected pack, versioned by its `rule_pack_version` and checked against that pack's entry in `VersionSet.rule_packs` (C-09, owner decision 2026-10-31).

### 10.5 Output `DossierValidation`

`{valid: bool, errors: list[{code: Literal["missing_basis", "invalid_reference", "missing_trace", "estimated_unknown", "missing_section", "invalid_recommendation"] †, section: int, claim_id: Id | None, message: str}]}`.

- The first four codes are † names for the FR-DOS-02, FR-DOS-03, and FR-TRC-04 checks.
- **`missing_section`** (FR-DOS-10) and **`invalid_recommendation`** (FR-DOS-04) were **approved by the project owner on 2026-10-31**, so every §10.6 rule has a code.
- `valid` is `false` exactly when `errors` is non-empty.
- Section-level errors (`missing_section`, `invalid_recommendation`) have `claim_id = null`. A `missing_section` error names the section number expected at the faulty position. A count beyond ten is reported against section 10. `invalid_recommendation` is reported against section 6 (recommendation and rationale, spec §7.7).

### 10.6 Validation rules

| Rule | Source |
|------|--------|
| Every material claim has a `basis` | FR-DOS-02, NFR-07 |
| Every evidence, fact, quote, and trace reference resolves | FR-DOS-02 |
| Every derived claim references at least one trace entry | FR-DOS-02 |
| Every derived claim carries non-empty claim-level `supporting_inputs` | FR-API-20, NFR-07 |
| Every run output has a trace entry; otherwise the run is invalid | FR-TRC-04 |
| An unknown value is shown as "Unknown"; it never carries a value | FR-DOS-03 |
| Every section is present; empty sections say "Not available" with a reason (`missing_section`) | FR-DOS-10 |
| The recommendation equals the highest-ranked compliant candidate, or `null` (`invalid_recommendation`) | FR-DOS-04 |
| A claim with a value has the value's `basis`, `source`, and `supporting_inputs` | P-51 (2026-10-31) |
| Every claim's references equal the complete transitive closure, sorted, with no unresolved dependency or cycle (`invalid_reference`, `missing_trace`) | FR-DOS-02; D-F (2026-10-31) |
| A derived fact is read through its `SEN-DER-01` trace entry, never by its fact ID; a claim whose `fact_ids` include a derived fact bypasses its derivation (`missing_trace`). A derived fact with no entry blocks the dossier (`DossierBlocked`) | FR-DOS-02, FR-SEN-11 (owner decision 2026-10-31) |

### 10.7 Failure behavior

Validation failure is **not** an exception. `valid = false` is returned, and the orchestrator blocks `PENDING_APPROVAL` or rejects the edit and rolls back the variant, auditing the failure (FR-DOS-02, FR-WS-14).

### 10.8 Example claim

**Partial illustration, not schema-valid.** This example shows only the shape of a derived claim's value, basis, and references. It omits required fields from the current contract:

- the claim-level `supporting_inputs` (§10.4);
- the claim-level `source` (propagated, §1.6);
- the nested `TracedValue` fields `source`, `supporting_inputs`, `basis_summary`, `null_meaning`, and `unknown_reason` (§1.3).

With P-51 resolved, the claim's `basis`, `source`, and `supporting_inputs` must equal the value's (§10.4 rules). The JSON below is syntactically valid, but that does not make it a valid Pydantic instance of `MaterialClaim`.

```json
{
  "claim_id": "clm-12", "section": 3, "kind": "quantity",
  "text": "Unmet demand before arrival: 420 inventory units",
  "value": {"value": 420, "unit": "inventory_units", "basis": "derived", "trace_id": "tr-33"},
  "basis": "derived",
  "references": {"fact_ids": ["f-opening", "f-demand"], "evidence_ids": [], "quote_ids": [], "trace_ids": ["tr-33"]}
}
```

---

## 11. Decision Orchestrator

### 11.1 Responsibility

Coordinates the pipeline in the order of spec §6.1. It enforces the state machine (spec §7.8), manages the decision variant, selects the recommendation, enforces dossier-version-bound approval, records simulated execution, writes the audit log, and is the only component that persists data or calls adapters (FR-ORC-01 to FR-ORC-11).

### 11.2 Execution boundary

Application layer. Called only by FastAPI route handlers (architecture §9.5). Each use case receives an `ExecutionContext` and returns a typed result or a `ContractError`. Persistence technology and transaction mechanism are pending (architecture ADR-05 and ADR-06). The contract requires only that all writes and audit entries of one use case commit together or not at all (FR-AUD-04, FR-ORC-09).

**`ExecutionContext`** †: `{actor_id: Id | None, actor_role: Role | None, now: UtcTimestamp, id_generator}`. Actor and role come only from the server-side session (FR-AUTH-06).

### 11.3 Decision record

| Field | Type | Notes |
|-------|------|-------|
| `decision_id` | `ClientScenarioKey` | Equals `scenario_id` (spec §7.8); client-supplied, not server-generated |
| `state` | `DecisionState` | |
| `analyzer` | `{analyzer_id, analyzer_version} \| None` | Set on routing |
| `workspace_id` | `Id \| None` | Set on `DETECTED` |
| `decision_variant_id` | `Id \| None` | |
| `current_run_id` | `Id \| None` | Latest valid run of the decision variant |
| `current_dossier_version` | `str \| None` | |
| `recommended_candidate_id` | `str \| None` | |
| `source` | `Source` | `trace_workflow` (owner decision D-C, 2026-10-31). The recommendation's provenance is on the linked run, dossier, and recommendation claim. |
| `approval` † | `{candidate_id, dossier_version, audit_id: int} \| None` | The approver, comment, acknowledgements, and time are in the user-action audit entry `audit_id` (`source = user_input`; D-C) |
| `rejection` † | `{audit_id: int} \| None` | The reason, rejecting user, and time are in that user-action audit entry (D-C) |
| `execution` † | `{source: "simulated", executed_by, executed_at} \| None` | FR-ORC-07 |
| `withdrawal` † | `{audit_id: int} \| None` | FR-SEN-16; the reason, user, and time are in that user-action audit entry (D-C) |

### 11.4 State transitions (unchanged from spec §7.8)

| From | To | Guard |
|------|----|-------|
| `RECEIVED` | `NEEDS_CLARIFICATION` | Router or interpreter outcome |
| `NEEDS_CLARIFICATION` | `RECEIVED` | Answers submitted |
| `RECEIVED` | `COVERAGE_UNAVAILABLE` | Router outcome |
| `COVERAGE_UNAVAILABLE` | `RECEIVED` | New input or reclassification |
| `RECEIVED` | `DETECTED` | Type confirmed and exactly one supported analyzer; workspace created |
| `DETECTED` → `ASSESSED` → `OPTIONS_GENERATED` → `COMPLIANCE_CHECKED` → `PENDING_APPROVAL` | | First valid run of the decision variant |
| `PENDING_APPROVAL` | `APPROVED` | Approval guards (§11.6) |
| `PENDING_APPROVAL` | `REJECTED` | Approver, non-empty reason |
| `APPROVED` | `EXECUTED_SIMULATED` | Approver, explicit execute |
| `RECEIVED`, `NEEDS_CLARIFICATION`, `COVERAGE_UNAVAILABLE` | `WITHDRAWN` | Authenticated user, reason |

Any other transition returns `INVALID_TRANSITION` †, changes nothing, and is audited (FR-ORC-02). Later decision-variant runs in `PENDING_APPROVAL` update `current_run_id` and `current_dossier_version` without a state change. A decision whose valid run never succeeds may be withdrawn from `DETECTED` to `COMPLIANCE_CHECKED` (P-41, resolved 2026-11-01).

**Implemented (M9, 2026-11-01):** `app/models/decision.py::DecisionRecord` (`source = trace_workflow`), `app/orchestrator/` (`state_machine.py`, `pipeline.py`, `orchestrator.py` with every §11.6 use case except the Should and optional ones, `codec.py`, `locks.py`, `persistence/` with SQLite schema, triggers, and repositories), and `app/auth/` (demo users, in-memory sessions). Status codes follow P-43's recommendation (409, 422, 422; the API is M10). C-07 (`CANDIDATE_NOT_COMPLIANT`) is reported as 422 until decided. **Open:** intake does not yet turn dataset records into adapter facts, so a route-plan scenario states its shipment quantity and packaging (D3).

### 11.5 Recalculation pipeline (one run)

1. Validate edits (Workspace).
2. Resolve effective inputs, with bases from the Evidence Manager.
3. Load `required_data` through the Simulated Data Adapter.
4. Call `analyzer.run`.
5. Call the Compliance Engine with the selected rule packs.
6. Select the recommendation: the highest-ranked candidate whose `compliant = true`, otherwise `null` (FR-ORC-03).
7. Build and validate the dossier.
8. Compute `changed_outputs`.
9. If everything is valid, persist the variant overrides, the immutable run, the decision pointers (decision variant only), and the audit entries in one commit. If anything fails, commit nothing except the audit of the failure.

### 11.6 Use-case operations

Endpoints are from spec §10.15 and §10.17. "Any role" means any valid session (FR-AUTH-07).

| Operation | Request | Result | Role | Errors |
|-----------|---------|--------|------|--------|
| `submit_scenario` | `ScenarioInput` | `Scenario` + state, workspace and first run if routed | Any | `SCENARIO_INPUT_EMPTY`, `FIELD_INVALID` (422); `IDEMPOTENCY_CONFLICT` (409, same ID different content); `OPEN_DECISION_EXISTS` (409, with open decision ID) |
| `get_scenario` | `scenario_id` | Scenario, questions, coverage report | Any | Unknown ID (**P-42**; architecture ADR-16 recommends 404) |
| `submit_clarifications` | answers, confirmations, type confirmation | Updated scenario and state | Any | `ASSUMPTION_RATIONALE_REQUIRED`, `FIELD_INVALID` (422) |
| `add_evidence` | `EvidenceInput` | `EvidenceRecord` | Any | §9.4 |
| `verify_evidence` | `evidence_id` | Updated effective status; re-run if a decision-variant input links it (FR-EVD-07) | Any | §9.4 |
| `withdraw_scenario` | `reason` | `WITHDRAWN` | Any | `INVALID_TRANSITION`; `FIELD_INVALID` for an empty reason |
| `get_workspace` | `workspace_id` | Variants, decision variant, evaluated controls | Any | — |
| `create_variant` | source, name | `Variant` + its run | Any | `VARIANT_LIMIT_EXCEEDED` (422) |
| `edit_variant` | `list[InputEdit]` | New `Run` | Any | §8.5 |
| `reset_variant` | `variant_id` | New `Run` | Any | `VARIANT_LOCKED` (409) |
| `get_run` | `run_id` | `Run` | Any | — |
| `compare_variants` | 2–4 IDs | `ComparisonView` | Any | `FIELD_INVALID` |
| `set_decision_variant` | `variant_id` | New dossier version | Any (architecture ADR-32 pending) | `VARIANT_LOCKED`, `INVALID_TRANSITION` |
| `get_decision`, `get_dossier`, `get_audit` | `decision_id` | Records | Any | — |
| `approve` | `{candidate_id, dossier_version, comment?, acknowledgements?}` | `APPROVED` | **Approver** | See guards below |
| `reject` | `{reason}` | `REJECTED` | **Approver** | `FIELD_INVALID` (empty reason); `INVALID_TRANSITION` |
| `execute` | — | `EXECUTED_SIMULATED` | **Approver** | `INVALID_TRANSITION` if not `APPROVED` |
| `list_runs`, `replay_run` | — | **Should** (FR-API-21) | Any | — |
| `generate_explanation` | — | **Optional** (FR-API-18), non-authoritative | Any | Fallback, never an error, on LLM failure (FR-LLM-02) |
| `health` | — | FR-API-19 fields; no secrets | None | — |

**Approval guards, checked in this order (FR-ORC-04, FR-AUTH-06).** Every refusal is audited, and state is unchanged.

1. Valid session → else `UNAUTHENTICATED` (401).
2. Role `approver` → else `FORBIDDEN` (403).
3. State `PENDING_APPROVAL` → else `INVALID_TRANSITION` (status **P-43**).
4. The candidate belongs to the current dossier → else `CANDIDATE_NOT_IN_DOSSIER` † (status **P-43**).
5. `dossier_version` equals `current_dossier_version` → else `STALE_DOSSIER_VERSION` (409; EC-DOS-03).
6. Fresh server-side compliance re-evaluation with the current rule config passes → else `CANDIDATE_NOT_COMPLIANT` (403 or 422 per EC-ORC-01: **C-07**).
7. Required acknowledgements are present → else `ACKNOWLEDGEMENT_REQUIRED` † (422).
8. The guarded state update succeeds → else `CONCURRENT_MODIFICATION` (409; FR-ORC-09).

Client-supplied compliance flags, user IDs, roles, and approver names are ignored (FR-ORC-04, FR-AUTH-06). No auto, timeout, bulk, or system-actor approval exists (FR-ORC-08).

**Example request and result**

```json
{"request": {"candidate_id": "OPT-A", "dossier_version": "9f2c…", "comment": "Use stock transfer"},
 "result": {"decision_id": "scn-insulin", "state": "APPROVED",
            "approval": {"candidate_id": "OPT-A", "dossier_version": "9f2c…", "audit_id": 42}}}
```

### 11.7 Audit entry (FR-AUD-02)

| Field | Type | Required |
|-------|------|----------|
| `audit_id` | `int` (sequential) | Yes |
| `timestamp` | `UtcTimestamp` | Yes |
| `decision_id` | `ClientScenarioKey \| None` | Yes; `null` for events without a decision, such as logins (architecture §8.6, Recommended) |
| `actor` | `str` | Yes: component name or session user ID |
| `action` | `str` | Yes. The action vocabulary is **P-44**. |
| `previous_state`, `new_state` | `DecisionState \| None` | Yes |
| `input_summary`, `output_summary` | `str` | Yes; never secrets (FR-AUD-05) |
| `rule_set_version` | `str \| None` | Yes where relevant |
| `analyzer_id`, `analyzer_version` | `str \| None` | Where relevant |
| `variant_id`, `run_id`, `dossier_version` | `Id \| None`, `Id \| None`, `str \| None` | Where relevant |
| `source` | `Source` | Yes: `user_input` for user actions; the summarized record's source for entries summarizing a data record; `sap_genai_hub` for LLM outputs (FR-AUD-06); `trace_workflow` for pure state transitions (D-D, 2026-10-31) |
| `authoritative` | `bool \| None` | `false` for LLM outputs (FR-AUD-06) |
| `model_name` | `str \| None` | For LLM outputs: the model, or `template` |

An audit write failure aborts the use case: nothing is committed, and an error is returned (FR-AUD-04). There is no update or delete operation (FR-AUD-03).

### 11.8 Optional LLM boundary

When verified and enabled (`TRACE_LLM_ENABLED=true`), the orchestrator calls the LLM client outside the run pipeline (FR-LLM-05). Every output passes FR-LLM-08 validators before being stored or shown, is labelled non-authoritative, and is audited. Proposals become facts only through `submit_clarifications` confirmations. No endpoint triggers proposals or summaries yet: **P-45** (architecture ADR-21).

---

## 12. Error code catalog

All codes are † (Recommended names). Statuses follow architecture §9.4.

| Code | HTTP | Meaning | Source |
|------|------|---------|--------|
| `SCENARIO_INPUT_EMPTY` | 422 | Neither description nor structured facts | FR-SEN-01 |
| `FIELD_INVALID` | 422 | Type, unit, range, or required-field error; names the field | FR-SEN-03, FR-WS-05, FR-CLK-02 |
| `ASSUMPTION_RATIONALE_REQUIRED` | 422 | Assumption without rationale | FR-SEN-10 |
| `UNKNOWN_EVIDENCE` | 422 | Link to an unknown evidence ID | FR-EVD-06 |
| `CONTROL_DISABLED` | 422 | Edit to a disabled control | FR-WS-12 |
| `CONTROL_UNSUPPORTED` | 422 | Edit to a deferred or unsupported control | FR-WS-11 |
| `REQUIRED_INPUT_UNKNOWN` | 422 | Required input set to unknown in the workspace | FR-WS-13 |
| `DELAY_TABLE_MISSING` | 422 | Capacity restriction without a capacity-delay table, or weather on an element with no weather-delay table | FR-TTC-05 |
| `VARIANT_LIMIT_EXCEEDED` | 422 | More than 10 variants | FR-WS-02 |
| `ACKNOWLEDGEMENT_REQUIRED` | 422 | Missing required acknowledgement (Should path) | FR-CMP-04 |
| `DOSSIER_INVALID` | Pending (**P-43**) | Edit rejected because its dossier failed validation | FR-WS-14 |
| `IDEMPOTENCY_CONFLICT` | 409 | Same `scenario_id`, different content | FR-SEN-14 |
| `OPEN_DECISION_EXISTS` | 409 | Non-terminal decision exists for the shipment | FR-SEN-15 |
| `STALE_DOSSIER_VERSION` | 409 | Approval references an old version | FR-ORC-04 |
| `CANDIDATE_ID_CONFLICT` | 422 | A supply option's `option_id` equals a route profile ID of the scenario (§8.3 rule 6). `field` names the option, e.g. `candidate_options.2.option_id`; the message names both IDs and their sources. Raised by `validate_edits` and by baseline workspace creation; nothing is committed and the refusal is audited | CID-1, P-26 (owner decisions 2026-10-31) |
| `VARIANT_LOCKED` | 409 | Edit to a locked decision variant | FR-WS-15 |
| `CONCURRENT_MODIFICATION` | 409 | Lost a race | FR-ORC-09 |
| `INVALID_TRANSITION` | Pending (**P-43**) | Transition not in spec §7.8 | FR-ORC-02 |
| `CANDIDATE_NOT_COMPLIANT` | 403 or 422 (**C-07**) | Non-compliant candidate | EC-ORC-01 |
| `CANDIDATE_NOT_IN_DOSSIER` | Pending (**P-43**) | Candidate from another decision | EC-ORC-03 |
| `UNAUTHENTICATED` | 401 | No, malformed, unknown, or expired session | FR-AUTH-06 |
| `FORBIDDEN` | 403 | Wrong role | FR-AUTH-06 |
| `NOT_FOUND` | 404 (architecture ADR-16, Recommended) | Unknown ID | Not specified |
| `RULE_PACK_UNAVAILABLE` | 500 (Recommended) | Missing or invalid rule pack; fail closed | FR-CMP-02 |
| `ANALYZER_FAILED`, `TTCE_PRECONDITION_VIOLATED`, `PLANNER_DUPLICATE_CANDIDATE_ID` | 500 (Recommended) | Contract violations; fail closed | FR-RTE-09, NFR-04 |
| `AUDIT_WRITE_FAILED` | 500 (Recommended) | Nothing committed | FR-AUD-04 |

---

## 13. Pending Specification register

| ID | Topic | What is missing | Recommendation (not approved) |
|----|-------|-----------------|-------------------------------|
| P-01 | Leg mode | Whether a leg may be `multimodal` | Legs use single modes; `multimodal` applies only to route profiles |
| P-02 | Season and weather-condition values | Full value sets | Validate against values present in the dataset |
| P-03 | Capacity % range | Bounds | Integer 0–100 |
| P-04 | Currency validation | ISO list vs. pattern | Three-letter uppercase pattern for the MVP |
| P-05 | Unknown vs. "does not occur" representation | Envelope shape | **Approved by owner:** `TracedValue` as in §1.3, including `null_meaning`. Recorded in spec §7.1 and `CLAUDE.md` §8.1. |
| P-06 | Unit vocabulary | Unit strings for facts and values | **Approved by the owner:** the fixed set `inventory_units`, `hours`, `day`, `kg`, `celsius`, `minor_units`, `basis_points` (owner confirmation 2026-10-31; no earlier written record of the approval was found in the repo). `day` is the one day unit, for day numbers and for counts of days alike (never `days`); a fact's claim kind (date or duration) comes from its analyzer schema field type, not its unit. |
| P-07 | Output paths | Format for `changed_outputs`, `dependent_outputs`, `output_ref`, and `InputRef.path` | **Approved by owner (2026-10-31):** RFC 6901 JSON Pointer (`JsonPointer`, §1.2). Replaces the dot-path recommendation, which was ambiguous for IDs containing dots. |
| P-08 | Version strings | `analyzer_version`, `clock_conventions_version`, dataset version value | **`clock_conventions_version = clock-v1` approved by the owner (2026-10-31).** Still recommended: `transport_disruption-v1`; dataset version from its manifest |
| P-09 | Unmapped facts | Field to mark them | `mapping_status` |
| P-10 | Keyword table | File structure | List of `{phrase, type, subtype}` with a version |
| P-11 | Evidence and assumptions on intake facts | Whether `structured_facts` may carry them | Allow `evidence_ids`; assumptions via clarification only |
| P-12 | `dataset_ref` | Structure | `{product_id, current_node, destination_node, current_route_profile_id}` |
| P-13 | Multiple keyword matches | Representation and handling | Return all suggestions; user confirms one |
| P-14 | Question templates | Template set and wording | One template per input type, plus conflict, type, and analyzer-choice templates |
| P-15 | Unknown `question_id` | Error and status | **Resolved** (owner, 2026-11-01): `UNKNOWN_REFERENCE`, 422 |
| P-16 | Input-schema type vocabulary | Type names | Reuse the §1.2 primitives |
| P-17 | "One of" requirements | Representation | `required_group` |
| P-18 | `required_data` | Request structure | **Resolved** (owner-approved TD default, 2026-11-01): `DataRequest{entity_type, ids: list \| None}` (§3.4) |
| P-19 | Leg references | Stable leg identifier for excursions and overrides | 1-based leg index within the profile |
| P-20 | Quote-to-alternative link | Field name | `profile_id` |
| P-21 | Output ordering | Order of alternatives and candidates in outputs | **Approved by owner (2026-10-31), as presentation order (PO-1):** ascending by ID in code-point order, defined explicitly (§8.3) and never taken from JSON serialization |
| P-22 | Partial timelines | Shape when transit becomes unknown mid-route | Known legs filled; later legs `null`; reason given |
| P-23 | Quote validity window | Inclusive or exclusive bounds | Inclusive both ends |
| P-24 | Zero-quantity receipts | Valid or not | Allow 0 (non-negative per FR-CLK-02) |
| P-25 | Supply-option compliance attributes | Field names for the nine rules | **Resolved** (D1, D2, owner, 2026-11-01): `SupplyOptionCompliance` (§6.3) |
| P-26 | Candidate IDs | Derivation | **Approved by owner (2026-10-31):** `profile_id` or `option_id`; unique across both (CID-1, §8.3) |
| P-27 | Candidate-ID ordering | Collation | **Approved by owner (2026-10-31):** Unicode code-point order; never insertion order or locale collation |
| P-28 | Rule-pack config file | Structure | JSON with pack ID, version, thresholds, rule list |
| P-29 | Rule reason codes | Vocabulary beyond `insufficient_data` | Small enum per rule plus free text |
| P-30 | Applicable rules | Definition | All nine always apply for `gdp_cold_chain` |
| P-31 | Workspace ID | Same as scenario ID? | **Resolved** (owner, 2026-11-01): equal to the scenario ID |
| P-32 | Edit addressing | Input names or control IDs | **Resolved** (owner, 2026-11-01): input names, checked against the enabled controls' `sets` |
| P-33 | Baseline edit | Error and status | **Resolved** (owner, 2026-11-01): `VARIANT_LOCKED`, 409 |
| P-34 | Web source | How to identify one for `retrieved_at` | Locator is an `http(s)` URL |
| P-35 | Excerpt length | Limit | Character limit set in config |
| P-36 | Verification storage | Without mutating records | **Resolved** (owner, 2026-11-01): separate append-only verification events (ADR-31) |
| P-37 | Verifying simulated evidence | Status code | **Resolved** (owner, 2026-11-01): 422 |
| P-38 | Values linked only to simulated evidence | Resulting basis | `simulated` |
| P-39 | Superseded evidence | Whether it counts toward basis | Only current records count |
| P-40 | Material-claim kinds | Vocabulary | **Resolved (2026-10-31, owner-directed):** `ClaimKind` = exactly the spec §7.7 list (`number`, `date`, `time`, `quantity`, `cost`, `duration`, `compliance_result`, `external_event_statement`) |
| P-41 | Stuck pre-approval decisions | Exit transition | **Resolved** (owner, 2026-11-01): `WITHDRAWN` from `DETECTED` to `COMPLIANCE_CHECKED`; spec §7.8 amended |
| P-42 | Unknown IDs | Status | **Resolved** (owner, 2026-11-01): 404 |
| P-43 | Status codes for invalid transition, candidate not in dossier, dossier-invalid edit | Codes | **Resolved** (owner, 2026-11-01): 409, 422, 422 |
| P-44 | Audit action vocabulary | Values | **Resolved** (owner, 2026-11-01): Technical Design §13.3 |
| P-45 | LLM proposal and summary triggers | Endpoints | Defer until the LLM is verified (architecture ADR-21) |
| P-46 | Client-supplied `scenario_id` | Format, length, and character-set constraints | — (decision needed) |
| P-47 | Server-generated fields in `EvidenceInput` | Reject the request (422) or ignore the fields | — (decision needed) |
| P-48 | `simulated_fixture` from clients | Whether a client may submit that `source_type` | — (decision needed) |
| P-49 | `name: value` parsing (FR-SEN-07, Should) | Matching rules: case, whitespace, value and unit syntax | — (decision needed before FR-SEN-07 is built) |
| P-50 | Proposed facts | `basis` before user confirmation (`key_value_parse`, `llm_proposed`) | — (decision needed) |
| P-51 | `MaterialClaim` provenance when `value` is present | Relationship between claim-level and value-level provenance | **Approved by owner (2026-10-31):** one atomic material assertion per claim; with a value, the claim's `basis`, `source`, and `supporting_inputs` equal the value's; complete transitive references (§10.4 rules) |

---

## 14. Source conflicts

These are identified, not resolved.

| ID | Conflict | Where | Effect on contracts |
|----|----------|-------|---------------------|
| C-01 | The dossier includes run and variant IDs (section 1) and the audit history (section 10), and `dossier_version` hashes the "canonical dossier JSON". Yet reset and identical inputs must reproduce the same version. | Spec §7.7, FR-DOS-07 vs. FR-WS-06, AC-15, AC-39, EC-WS-10 | **Resolved:** owner approved architecture ADR-09 on 2026-10-31. ADR-09A fixes the canonical JSON form; ADR-09B hashes sections 1–9 plus model and dataset versions and excludes run and variant IDs, timestamps, section 10, LLM narrative, and `dossier_version` itself, so AC-15 and AC-39 / EC-WS-10 can hold. |
| C-02 | Dossier generated "for every run of the decision variant" vs. "in every run" | Spec §7.7 vs. FR-DOS-01; FR-WS-07 and FR-WS-14 need a dossier per variant | **Resolved** (D5, owner, 2026-11-01): every run builds and validates a dossier (`Run.dossier` required); only the decision variant's latest valid run's dossier is the decision's and approvable (FR-WS-10). Spec §7.7 amended. |
| C-03 | Carrier qualification comes from a `qualified` flag in the dataset, but FR-GDP-05 places a "qualified-partner list" in the rule config | Spec §7.6 vs. FR-GDP-05 | Which input `GDP-PARTNER-01` uses is unclear |
| C-04 | FR-TTC-05 says the pure TTCE requirement "returns HTTP 422" | FR-TTC-05 vs. FR-TTC-01, FR-TTC-02 (pure) | Validation placed at the workspace and intake boundary (architecture ADR-19) |
| C-05 | `GDP-PARTNER-01`, `GDP-PARTNER-02`, and `GDP-TRANSIT-01` are defined for transport alternatives in the spec. `CLAUDE.md` adds supply-option meanings, but no attribute names exist. | Spec §10.8 vs. `CLAUDE.md` §6 | **Resolved** (D1, D2, owner, 2026-11-01): attribute names in §6.3 |
| C-06 | The spec uses the literal `unknown` for inputs and statuses and `null` for "does not occur", without a single representation | Spec §7.6, §8.1, §9.5 | **Resolved:** P-05 approved; recorded in spec §7.1 and `CLAUDE.md` §8.1 |
| C-07 | Approving a non-compliant candidate returns "403 or 422" | EC-ORC-01 | **Resolved** (owner, 2026-11-01): 422 (the actor is authorized; the request is invalid) |
| C-08 | Every output needs a formula or rule ID in its trace, but Stock-out Clock rules have no IDs | FR-TRC-01, FR-TRC-04 vs. spec §8 | **Resolved** (2026-10-31): owner approved `CLK-01` to `CLK-08` with rule version `clock-v1` (spec §8.3, `CLAUDE.md` §3.3). |
| C-09 | `rule_set_version` (FR-GDP-05) vs. rule-pack `version` (FR-CMP-01) | Spec §10.8 | **Resolved (owner, 2026-10-31):** distinct strings, both recorded; the pack version identifies the rules, `rule_set_version` the thresholds. GDP-* trace entries carry `rule_pack_version` and list their thresholds as `config` inputs identified by `rule_set_version` |
| C-10 | FR-API-20 and AC-11 require `source` on every record, but the `Source` values name only originating systems, not TRACE itself | Spec §7.1 vs. FR-API-20, NFR-07, AC-11 | **Decided (2026-10-31), except D-E2:** direct vs. propagated source with complete data dependencies; `trace_workflow` for workflow-only records (AC-11 amended); decision record and pure state-transition audit entries use `trace_workflow` (§1.6). D-E2 open (M2–M5 finding recorded; revisit in M8; non-blocking). Separate and open: SAP precedence, LLM-proposed facts. |
| C-11 | FR-TRC-01 needs a rule ID for every output, and FR-TRC-02 ends the recommendation trace at a "selection rule", but no document defined IDs for the six ranking keys or the selection rule | FR-TRC-01, FR-TRC-02, AC-43 vs. spec §10.7, `CLAUDE.md` §5 | **Resolved** (2026-10-31): owner approved `REC-RANK-01` to `REC-RANK-06` (the FR-REC-04 keys in order) and `REC-SELECT-01` (highest-ranked compliant candidate, or `null`), with rule version `recovery-planner-v1`, recorded as the required `VersionSet.recovery_planner_version` (spec §10.7, `CLAUDE.md` §5). |

---

## 15. Cross-check summary

| Check | Result |
|-------|--------|
| Spec §6 (components, analyzer contract, routing, recalculation) | All ten components have contracts (§2–§11). The analyzer interface follows §6.4 exactly (§3.4). Routing follows §6.5 (§3.7). |
| Spec §7 (data model) | Basis, source, facts, questions, evidence, workspace, variant, run, network entities, dossier, and states reuse spec names. Prose-only names are marked †. |
| Spec §8 (Stock-out Clock) | Conventions, zero-versus-null rules, and receipt-aware formulas are preserved (§5). The insulin golden values in §5.7 are unchanged. |
| Spec §9 (TTCE) | TT-00 to TT-10, TC-01 to TC-05, TQ-01 to TQ-03, statuses, units, and exclusions are preserved (§4). The TF-1 example in §4.7 matches spec §11.2. |
| Spec §10 | FR-SEN, FR-EVD, FR-RTE, FR-TRN, FR-TTC, FR-CLK, FR-REC, FR-CMP/FR-GDP, FR-WS, FR-TRC, FR-DOS, FR-ORC, FR-AUD, FR-LLM, FR-API, and FR-AUTH are reflected in the contracts. Should and Optional items are marked. |
| `CLAUDE.md` | The six ranking keys (§6.5), nine GDP rules (§7.5), table-validation behavior (§8.5), determinism, no fabrication, and simulated-vs-real labelling are preserved. |
| Architecture | Orchestrator-only persistence and adapters, pure engines, analyzer composition (ADR-04), and separate compliance and dossier calls are reflected throughout. |
