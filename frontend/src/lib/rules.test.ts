import { describe, expect, it } from "vitest";

import type { DecisionRecord, Dossier } from "../api/types";
import { canApprove, canRejectOrExecute, showsSimulatedBadge, sourcesIn } from "./rules";

const decision = (fields: Partial<DecisionRecord> = {}): DecisionRecord => ({
  decision_id: "d", state: "PENDING_APPROVAL", analyzer: null, workspace_id: "d", decision_variant_id: "v",
  current_run_id: "r", current_dossier_version: "abc", recommended_candidate_id: "C1", source: "trace_workflow",
  approval: null, rejection: null, execution: null, withdrawal: null, ...fields,
});
const dossier = (fields: Partial<Dossier> = {}): Dossier => ({
  sections: [], dossier_version: "abc", recommended_candidate_id: "C1", approvable_candidate_ids: ["C1", "C2"],
  required_role: "approver", simulated_notice: true, run_id: "r", variant_id: "v", generated_at: "t", ...fields,
});

describe("SimulatedBadge condition (FR-UI-14)", () => {
  it("shows when any displayed record is simulated", () => {
    expect(showsSimulatedBadge(sourcesIn({ facts: [{ source: "user_input" }, { nested: { source: "simulated" } }] }))).toBe(true);
  });
  it("never shows for workflow-only or user records", () => {
    expect(showsSimulatedBadge(sourcesIn([{ source: "trace_workflow" }, { source: "user_input" }]))).toBe(false);
  });
});

describe("Approve enablement (FR-UI-11)", () => {
  it("needs an approver, PENDING_APPROVAL, an approvable candidate, and the current version", () => {
    expect(canApprove("approver", decision(), dossier(), "C2")).toBe(true);
    expect(canApprove("planner", decision(), dossier(), "C2")).toBe(false);
    expect(canApprove("approver", decision({ state: "APPROVED" }), dossier(), "C2")).toBe(false);
    expect(canApprove("approver", decision(), dossier(), "C9")).toBe(false);
    expect(canApprove("approver", decision({ current_dossier_version: "new" }), dossier(), "C1")).toBe(false);
    expect(canApprove("approver", decision(), null, "C1")).toBe(false);
  });
  it("offers reject while pending and execute once approved, to approvers only", () => {
    expect(canRejectOrExecute("approver", decision())).toEqual({ reject: true, execute: false });
    expect(canRejectOrExecute("approver", decision({ state: "APPROVED" }))).toEqual({ reject: false, execute: true });
    expect(canRejectOrExecute("planner", decision({ state: "APPROVED" }))).toEqual({ reject: false, execute: false });
  });
});
