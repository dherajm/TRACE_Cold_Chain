// One function per endpoint of Technical Design §7.2 (rows 1 to 24 and 26). No business logic here:
// the server computes every estimate, rank, compliance result, recommendation, and dossier version.

import { request, type ClientOptions } from "./client";
import type {
  AnalyzerRegistration,
  AuditEntry,
  ComparisonView,
  DecisionRecord,
  Dossier,
  EvidenceRecord,
  Health,
  InputEdit,
  IntakeExtraction,
  Role,
  Run,
  ScenarioView,
  Variant,
  WorkspaceView,
} from "./types";

export function makeApi(options: ClientOptions) {
  const call = <T,>(method: string, path: string, body?: unknown) => request<T>(method, path, options, body);
  const id = encodeURIComponent;
  return {
    login: (user_id: string, password: string) =>
      call<{ token: string; user_id: string; role: Role }>("POST", "/auth/demo-login", { user_id, password }),
    logout: () => call<Record<string, never>>("POST", "/auth/logout"),
    health: () => call<Health>("GET", "/health"),
    analyzers: () => call<AnalyzerRegistration[]>("GET", "/analyzers"),
    network: () => call<Record<string, unknown>>("GET", "/datasets/network"),
    submitScenario: (input: unknown) => call<ScenarioView>("POST", "/scenarios", input),
    extractIntake: (description: string) => call<IntakeExtraction>("POST", "/intake/extract", { description }),
    getScenario: (scenarioId: string) => call<ScenarioView>("GET", `/scenarios/${id(scenarioId)}`),
    clarify: (scenarioId: string, body: unknown) =>
      call<ScenarioView>("POST", `/scenarios/${id(scenarioId)}/clarifications`, body),
    withdraw: (scenarioId: string, reason: string) =>
      call<ScenarioView>("POST", `/scenarios/${id(scenarioId)}/withdraw`, { reason }),
    addEvidence: (scenarioId: string, evidence: unknown) =>
      call<EvidenceRecord>("POST", `/scenarios/${id(scenarioId)}/evidence`, evidence),
    verifyEvidence: (evidenceId: string) => call<EvidenceRecord>("POST", `/evidence/${id(evidenceId)}/verify`),
    workspace: (workspaceId: string) => call<WorkspaceView>("GET", `/workspaces/${id(workspaceId)}`),
    createVariant: (workspaceId: string, source_variant_id: string, name: string) =>
      call<{ variant: Variant; run: Run }>("POST", `/workspaces/${id(workspaceId)}/variants`, { source_variant_id, name }),
    editVariant: (workspaceId: string, variantId: string, edits: InputEdit[]) =>
      call<Run>("PATCH", `/workspaces/${id(workspaceId)}/variants/${id(variantId)}`, { edits }),
    resetVariant: (workspaceId: string, variantId: string) =>
      call<Run>("POST", `/workspaces/${id(workspaceId)}/variants/${id(variantId)}/reset`),
    run: (runId: string) => call<Run>("GET", `/runs/${id(runId)}`),
    compare: (workspaceId: string, variantIds: string[]) =>
      call<ComparisonView>("GET", `/workspaces/${id(workspaceId)}/compare?variants=${variantIds.map(id).join(",")}`),
    setDecisionVariant: (decisionId: string, variant_id: string) =>
      call<DecisionRecord>("POST", `/decisions/${id(decisionId)}/decision-variant`, { variant_id }),
    decision: (decisionId: string) => call<DecisionRecord>("GET", `/decisions/${id(decisionId)}`),
    dossier: (decisionId: string) => call<Dossier>("GET", `/decisions/${id(decisionId)}/dossier`),
    approve: (decisionId: string, body: { candidate_id: string; dossier_version: string; comment?: string }) =>
      call<DecisionRecord>("POST", `/decisions/${id(decisionId)}/approve`, body),
    reject: (decisionId: string, reason: string) =>
      call<DecisionRecord>("POST", `/decisions/${id(decisionId)}/reject`, { reason }),
    execute: (decisionId: string) => call<DecisionRecord>("POST", `/decisions/${id(decisionId)}/execute`),
    audit: (decisionId: string) => call<AuditEntry[]>("GET", `/decisions/${id(decisionId)}/audit`),
  };
}

export type Api = ReturnType<typeof makeApi>;
