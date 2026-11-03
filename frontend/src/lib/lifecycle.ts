import type { AuditEntry, DecisionState } from "../api/types";

export const LIFECYCLE_STAGES = [
  { label: "Received", reachedBy: ["RECEIVED"] },
  { label: "Detected", reachedBy: ["DETECTED"] },
  { label: "Assessed", reachedBy: ["ASSESSED"] },
  { label: "Orchestrated", reachedBy: ["COMPLIANCE_CHECKED"] },
  { label: "Approval", reachedBy: ["PENDING_APPROVAL"] },
  { label: "Approved", reachedBy: ["APPROVED"] },
  { label: "Execution", reachedBy: ["EXECUTED_SIMULATED"] },
] as const;

const CURRENT_STAGE: Partial<Record<DecisionState, number>> = {
  RECEIVED: 0,
  NEEDS_CLARIFICATION: 0,
  COVERAGE_UNAVAILABLE: 0,
  DETECTED: 1,
  ASSESSED: 2,
  OPTIONS_GENERATED: 3,
  COMPLIANCE_CHECKED: 3,
  PENDING_APPROVAL: 4,
  APPROVED: 5,
  EXECUTED_SIMULATED: 6,
};

export interface LifecycleStageView {
  label: string;
  status: "complete" | "current" | "upcoming";
}

export function lifecycleStages(state: DecisionState, events: AuditEntry[]): {
  stages: LifecycleStageView[];
  currentIndex: number | null;
  outcome: string | null;
} {
  const reachedStates = new Set<DecisionState>();
  for (const event of events) {
    if (event.previous_state) reachedStates.add(event.previous_state);
    if (event.new_state) reachedStates.add(event.new_state);
  }
  const currentIndex = CURRENT_STAGE[state] ?? null;
  const outcome = state === "REJECTED" ? "Decision rejected"
    : state === "WITHDRAWN" ? "Scenario withdrawn" : null;

  const stages = LIFECYCLE_STAGES.map((stage, index): LifecycleStageView => {
    if (index === currentIndex) return { label: stage.label, status: "current" };
    const completed = stage.reachedBy.some((reached) => reachedStates.has(reached as DecisionState));
    return { label: stage.label, status: completed ? "complete" : "upcoming" };
  });
  return { stages, currentIndex, outcome };
}
