import { describe, expect, it } from "vitest";

import type { AuditEntry } from "../api/types";
import { lifecycleStages } from "./lifecycle";

function event(previous_state: AuditEntry["previous_state"], new_state: AuditEntry["new_state"]): AuditEntry {
  return {
    audit_id: 1, timestamp: "2026-11-03T10:00:00+00:00", decision_id: "decision-1", actor: "orchestrator",
    action: "state.transitioned", previous_state, new_state, input_summary: "", output_summary: "",
    variant_id: null, run_id: null, dossier_version: null, source: "trace_workflow", rule_set_version: null,
    analyzer_id: null, analyzer_version: null, authoritative: null, model_name: null,
  };
}

describe("decision lifecycle mapping", () => {
  it("maps assessment substates to the horizontal orchestrated stage", () => {
    const events = [event("DETECTED", "ASSESSED"), event("ASSESSED", "OPTIONS_GENERATED")];
    const result = lifecycleStages("OPTIONS_GENERATED", events);
    expect(result.stages.map((stage) => stage.status)).toEqual(["upcoming", "complete", "complete", "current", "upcoming", "upcoming", "upcoming"]);
    expect(result.stages[3].label).toBe("Orchestrated");
    expect(result.stages[4].label).toBe("Approval");
    expect(result.stages[6].label).toBe("Execution");
  });

  it("never marks unrecorded approval or execution as complete while awaiting approval", () => {
    const events = [event("COMPLIANCE_CHECKED", "PENDING_APPROVAL")];
    const result = lifecycleStages("PENDING_APPROVAL", events);
    expect(result.stages.map((stage) => stage.status)).toEqual(["upcoming", "upcoming", "upcoming", "complete", "current", "upcoming", "upcoming"]);
    expect(result.outcome).toBeNull();
  });

  it("shows terminal rejection without advancing later success stages", () => {
    const events = [event("PENDING_APPROVAL", "REJECTED")];
    const result = lifecycleStages("REJECTED", events);
    expect(result.outcome).toBe("Decision rejected");
    expect(result.stages.slice(5).map((stage) => stage.status)).toEqual(["upcoming", "upcoming"]);
  });
});
