// Hand-written TypeScript types mirroring the backend contract models (ADR-34; Technical Design §10.1).
// Only the fields the interface reads are listed; the server sends more.

export type Basis =
  | "user_provided"
  | "verified_evidence"
  | "unverified_evidence"
  | "assumption"
  | "simulated"
  | "derived"
  | "unknown";

export type Source = "simulated" | "user_input" | "sap_hana_cloud" | "sap_genai_hub" | "trace_workflow";

export type NullMeaning = "does_not_occur" | "unbounded" | "empty_horizon" | "not_needed" | "not_applicable";

export type DecisionState =
  | "RECEIVED"
  | "NEEDS_CLARIFICATION"
  | "COVERAGE_UNAVAILABLE"
  | "DETECTED"
  | "ASSESSED"
  | "OPTIONS_GENERATED"
  | "COMPLIANCE_CHECKED"
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "EXECUTED_SIMULATED"
  | "WITHDRAWN";

export type Role = "planner" | "approver";

export interface Money {
  amount_minor: number;
  currency: string;
}

export interface SupportingInput {
  ref: { kind: string; id: string; path: string | null };
  basis: Basis;
  value: unknown;
  rule_ids: string[];
}

export interface TracedValue<T = unknown> {
  value: T | null;
  null_meaning: NullMeaning | null;
  unit: string | null;
  basis: Basis;
  source: Source;
  supporting_inputs: SupportingInput[];
  trace_id: string | null;
  unknown_reason: string | null;
}

export interface Fact {
  fact_id: string;
  name: string;
  value: unknown;
  unit: string | null;
  basis: Basis;
  source: Source;
  extraction_method: string;
  evidence_ids: string[];
}

export interface DecisionRecord {
  decision_id: string;
  state: DecisionState;
  analyzer: { analyzer_id: string; analyzer_version: string } | null;
  workspace_id: string | null;
  decision_variant_id: string | null;
  current_run_id: string | null;
  current_dossier_version: string | null;
  recommended_candidate_id: string | null;
  source: Source;
  approval: { candidate_id: string; dossier_version: string; audit_id: number } | null;
  rejection: { audit_id: number } | null;
  execution: { source: "simulated"; executed_by: string; executed_at: string } | null;
  withdrawal: { audit_id: number } | null;
}

export interface Question {
  question_id: string;
  target: string;
  target_ref: string | null;
  prompt: string;
  reason: string;
  accepted_answer_forms: string[];
  options: string[] | null;
}

export interface MissingInput {
  input_name: string;
  analyzer_id: string;
  reason: string;
}

export interface ScenarioView {
  decision: DecisionRecord;
  scenario_type: string | null;
  scenario_subtype: string | null;
  type_status: string;
  facts: Fact[];
  missing_inputs: MissingInput[];
  conflicts: { conflict_id: string; input_name: string; values: { value: unknown; basis: Basis }[] }[];
  questions: Question[];
}

export interface ExtractedFactProposal {
  field_name: string;
  value: unknown;
  unit: string | null;
  source_text: string;
}

export interface IntakeExtraction {
  facts: ExtractedFactProposal[];
  suggested_type: string | null;
  suggested_subtype: string | null;
}

export interface InputSchemaField {
  name: string;
  type: string;
  unit: string | null;
  required: boolean;
  required_group: string | null;
  derivation: string | null;
  allows_unknown: boolean;
}

export interface ControlDefinition {
  control_id: string;
  label: string;
  sets: string[];
  dependent_outputs: string[];
  mvp_status: "supported" | "deferred" | "unsupported";
  status_label: string | null;
}

export interface EvaluatedControl extends ControlDefinition {
  enabled: boolean;
  disabled_reason: string | null;
  element_scope: Record<string, boolean> | null;
}

export interface AnalyzerRegistration {
  analyzer_id: string;
  version: string;
  scenario_types: string[];
  subtypes: string[];
  input_schema: InputSchemaField[];
  control_catalog_definition: ControlDefinition[];
}

export interface DayProjection {
  day: number;
  receipts: number;
  demand: number;
  demand_met: number;
  unmet_demand: number;
  end_of_day_inventory: number;
}

export interface InventoryImpact {
  horizon: { first_day: number; last_day: number | null; empty: boolean };
  projection: DayProjection[];
  days_of_cover: TracedValue<number>;
  breach_day: TracedValue<number>;
  stockout_day: TracedValue<number>;
  last_fully_covered_day: TracedValue<number>;
  uncovered_days: TracedValue<number>;
  total_unmet_demand: TracedValue<number>;
  min_end_of_day_inventory: TracedValue<number>;
  extra_to_avoid_stockout: { quantity: TracedValue<number>; needed_by_day: TracedValue<number> };
  extra_to_maintain_safety_stock: { quantity: TracedValue<number>; needed_by_day: TracedValue<number> };
  prevents_stockout: boolean;
  maintains_safety_stock: boolean;
  source: Source;
}

export interface UnknownInventoryImpact {
  status: "unknown";
  reason: string;
  source: Source;
  supporting_inputs: SupportingInput[];
}

export type Impact = InventoryImpact | UnknownInventoryImpact;

export interface TransportEstimate {
  profile_id: string;
  mode_class: string;
  status: string;
  status_reason: string | null;
  is_current_plan: boolean;
  total_transit_hours: TracedValue<number>;
  arrival_day: TracedValue<number>;
  cost: { total: TracedValue<Money>; currency: string } | null;
  legs: { leg_index: number; from_node: string; to_node: string; segment_id: string; mode: string }[];
  source: Source;
}

export interface CandidateEvaluation {
  candidate_id: string;
  candidate_kind: "transport_alternative" | "supply_option";
  is_current_plan: boolean;
  evaluable: boolean;
  not_ranked_reason: string | null;
  arrival_day: TracedValue<number>;
  inventory_impact: Impact;
  prevents_stockout: boolean | null;
  maintains_safety_stock: boolean | null;
  resulting_breach_day: TracedValue<number>;
  resulting_stockout_day: TracedValue<number>;
  resulting_total_unmet_demand: TracedValue<number>;
  cost: TracedValue<Money>;
  rank: number | null;
  source: Source;
}

export interface RuleResult {
  rule_id: string;
  passed: boolean;
  reason: string;
}

export interface ComplianceResult {
  candidate_id: string;
  rule_results: Record<string, RuleResult>;
  compliant: boolean;
  compliance_status: string;
  rule_pack_id: string;
  rule_pack_version: string;
  rule_set_version: string;
  source: Source;
}

export interface RunOutputs {
  analyzer_output: {
    transport_estimates: {
      alternatives: Record<string, TransportEstimate>;
      unavailable_modes: Record<string, { mode_class: string; reason: string }>;
    } | null;
    transport_section_note: string | null;
    baseline_arrival: TracedValue<number>;
    baseline_impact: Impact;
    recovery: {
      status: string;
      candidates: Record<string, CandidateEvaluation>;
      cost_comparability: { comparable: boolean; currencies: string[]; note: string | null } | null;
    };
  };
  compliance_results: Record<string, ComplianceResult>;
  recommended_candidate_id: string | null;
}

export interface TraceEntry {
  trace_id: string;
  source: Source;
  output_ref: string;
  rule_id: string;
  rule_version: string;
  inputs: SupportingInput[];
  intermediate_values: Record<string, unknown>;
}

export interface Run {
  run_id: string;
  variant_id: string;
  sequence: number;
  outputs: RunOutputs;
  trace: TraceEntry[];
  dossier_version: string;
  changed_outputs: string[];
  effective_input_snapshot: { facts: Fact[]; unknown_inputs: string[] };
  source: Source;
}

export interface Variant {
  variant_id: string;
  name: string;
  parent_variant_id: string | null;
  input_overrides: Fact[];
  is_baseline: boolean;
}

export interface WorkspaceView {
  workspace: {
    workspace_id: string;
    baseline_variant_id: string;
    variant_ids: string[];
    decision_variant_id: string;
  };
  variants: Variant[];
  controls: EvaluatedControl[];
}

export interface InputEdit {
  input_name: string;
  value: unknown;
  unit: string | null;
  as_assumption: boolean;
  rationale: string | null;
  evidence_ids: string[];
}

export interface MaterialClaim {
  claim_id: string;
  section: number;
  kind: string;
  text: string;
  value: TracedValue | null;
  basis: Basis;
  source: Source;
  supporting_inputs: SupportingInput[];
  references: { fact_ids: string[]; evidence_ids: string[]; quote_ids: string[]; trace_ids: string[] };
}

export interface DossierSection {
  number: number;
  title: string;
  available: boolean;
  not_available_reason: string | null;
  claims: MaterialClaim[];
  content: Record<string, unknown>;
}

export interface Dossier {
  sections: DossierSection[];
  dossier_version: string;
  recommended_candidate_id: string | null;
  approvable_candidate_ids: string[];
  required_role: "approver";
  simulated_notice: boolean;
  run_id: string;
  variant_id: string;
  generated_at: string;
}

export interface AuditEntry {
  audit_id: number;
  timestamp: string;
  decision_id: string | null;
  actor: string;
  action: string;
  previous_state: DecisionState | null;
  new_state: DecisionState | null;
  input_summary: string;
  output_summary: string;
  variant_id: string | null;
  run_id: string | null;
  dossier_version: string | null;
  source: Source;
  rule_set_version: string | null;
  analyzer_id: string | null;
  analyzer_version: string | null;
  authoritative: boolean | null;
  model_name: string | null;
}

export interface EvidenceRecord {
  evidence_id: string;
  source_type: string;
  source_reference: string;
  verification_status: string;
  verified_by: string | null;
  limitations: string;
  source: Source;
}

export interface ComparisonView {
  variant_ids: string[];
  input_differences: { input_name: string; values_by_variant: Record<string, unknown> }[];
  candidates: {
    candidate_id: string;
    by_variant: Record<
      string,
      {
        arrival_day: unknown;
        transit_hours: unknown;
        cost: unknown;
        compliant: boolean | null;
        rank: number | null;
        status: string;
        compliance_findings: RuleResult[];
      }
    >;
  }[];
  inventory_metrics: Record<string, Impact>;
  recommendation: Record<string, string | null>;
  dossier_version: Record<string, string>;
}

export interface Health {
  status: string;
  data_adapter: string;
  analyzers: string[];
  dataset_version: string;
  sap_genai_hub_enabled: boolean;
  auth_configured: boolean;
  auth_mode: string;
}

export interface Session {
  token: string;
  user_id: string;
  role: Role;
}
