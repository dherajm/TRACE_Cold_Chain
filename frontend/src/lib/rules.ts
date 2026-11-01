// Interface rules that decide what is shown, never what is computed (Technical Design §10.2; FR-UI-11, FR-UI-14).

import type { DecisionRecord, Dossier, Role, Source } from "../api/types";

/** FR-UI-14: the SIMULATED badge shows when any displayed record is simulated; workflow records never count. */
export function showsSimulatedBadge(sources: Iterable<Source | null | undefined>): boolean {
  for (const source of sources) {
    if (source === "simulated") return true;
  }
  return false;
}

/** Collect every `source` field in a JSON value (records nest), so the badge sees all displayed records. */
export function sourcesIn(value: unknown, found: Source[] = []): Source[] {
  if (Array.isArray(value)) {
    for (const item of value) sourcesIn(item, found);
  } else if (value && typeof value === "object") {
    for (const [key, item] of Object.entries(value)) {
      if (key === "source" && typeof item === "string") found.push(item as Source);
      else sourcesIn(item, found);
    }
  }
  return found;
}

/**
 * FR-UI-11: Approve is offered only to an approver, only in PENDING_APPROVAL, only for a candidate the current
 * dossier lists as approvable, and only for the dossier version on screen. The server re-checks every guard.
 */
export function canApprove(role: Role | undefined, decision: DecisionRecord | null, dossier: Dossier | null,
                           candidateId: string): boolean {
  return (
    role === "approver" &&
    decision?.state === "PENDING_APPROVAL" &&
    dossier !== null &&
    dossier.dossier_version === decision.current_dossier_version &&
    dossier.approvable_candidate_ids.includes(candidateId)
  );
}

export function canRejectOrExecute(role: Role | undefined, decision: DecisionRecord | null): { reject: boolean; execute: boolean } {
  const approver = role === "approver";
  return { reject: approver && decision?.state === "PENDING_APPROVAL", execute: approver && decision?.state === "APPROVED" };
}
