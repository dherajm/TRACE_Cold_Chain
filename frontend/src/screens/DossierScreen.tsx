// The decision dossier and approval (Phase 5 batch 6; spec §7.7; FR-UI-11 to FR-UI-13): every section, every claim
// with its basis, the dossier version, and Approve / Reject / Execute. Buttons are a convenience: the server
// enforces every approval guard (FR-ORC-04), including the dossier version shown here (EC-DOS-03).

import { useCallback, useEffect, useState } from "react";

import type { DecisionRecord, Dossier } from "../api/types";
import { BasisLabel, Card, ErrorBanner } from "../components/common";
import { canApprove, canRejectOrExecute } from "../lib/rules";
import { useSession } from "../session/SessionContext";

export function DossierScreen({ decisionId, onAudit }: { decisionId: string; onAudit: () => void }) {
  const { api, session } = useSession();
  const [decision, setDecision] = useState<DecisionRecord | null>(null);
  const [dossier, setDossier] = useState<Dossier | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [candidate, setCandidate] = useState("");
  const [comment, setComment] = useState("");
  const [reason, setReason] = useState("");

  const load = useCallback(async () => {
    const record = await api.decision(decisionId);
    setDecision(record);
    if (record.current_run_id) {
      const current = await api.dossier(decisionId);
      setDossier(current);
      setCandidate((c) => c || current.recommended_candidate_id || "");
    }
  }, [api, decisionId]);
  useEffect(() => { load().catch(setError); }, [load]);

  async function act(action: () => Promise<DecisionRecord>) {
    setError(null);
    try {
      setDecision(await action());
      await load();
    } catch (caught) {
      setError(caught);
      await load().catch(() => undefined);
    }
  }

  if (!decision) return <><ErrorBanner error={error} /><p className="muted">Loading decision…</p></>;
  const allowed = canRejectOrExecute(session?.role, decision);
  const approvable = canApprove(session?.role, decision, dossier, candidate);

  return (
    <div className="stack">
      <Card title={`Decision ${decisionId}`} actions={<button type="button" className="secondary" onClick={onAudit}>Audit trail</button>}>
        <p>State: <strong>{decision.state}</strong>
          {decision.approval ? <> · approved <strong>{decision.approval.candidate_id}</strong></> : null}
          {decision.execution ? <> · executed (simulated) by {decision.execution.executed_by}</> : null}</p>
        {dossier ? <p className="muted small">Dossier version <code>{dossier.dossier_version}</code></p> : null}
        {decision.state === "PENDING_APPROVAL" ? (
          <div className="approval">
            <label>Candidate
              <select value={candidate} onChange={(e) => setCandidate(e.target.value)}>
                {(dossier?.approvable_candidate_ids ?? []).map((id) => <option key={id} value={id}>{id}{id === dossier?.recommended_candidate_id ? " (recommended)" : ""}</option>)}
              </select>
            </label>
            <input placeholder="comment (optional)" value={comment} onChange={(e) => setComment(e.target.value)} />
            <button type="button" disabled={!approvable} title={session?.role !== "approver" ? "Only an approver can approve" : ""}
                    onClick={() => act(() => api.approve(decisionId, { candidate_id: candidate,
                                                                    dossier_version: dossier?.dossier_version ?? "", comment }))}>
              Approve</button>
            <input placeholder="rejection reason" value={reason} onChange={(e) => setReason(e.target.value)} />
            <button type="button" className="danger" disabled={!allowed.reject || !reason.trim()}
                    onClick={() => act(() => api.reject(decisionId, reason))}>Reject</button>
          </div>
        ) : null}
        {allowed.execute ? (
          <button type="button" onClick={() => act(() => api.execute(decisionId))}>Execute (simulated)</button>
        ) : null}
        {session?.role !== "approver" ? <p className="muted small">Signed in as a planner: approval actions need an approver.</p> : null}
        <ErrorBanner error={error} />
      </Card>
      {dossier ? dossier.sections.map((section) => (
        <Card key={section.number} title={`${section.number}. ${section.title}`}>
          {!section.available ? <p className="muted">Not available: {section.not_available_reason}</p> : null}
          {section.claims.length ? (
            <ul className="claims">
              {section.claims.map((claim) => (
                <li key={claim.claim_id}>{claim.text} <BasisLabel basis={claim.basis} />
                  {claim.source === "simulated" ? <span className="badge badge-simulated small">SIMULATED</span> : null}</li>
              ))}
            </ul>
          ) : null}
          {section.available && Object.keys(section.content).length ? (
            <details><summary>Details</summary><pre>{JSON.stringify(section.content, null, 2)}</pre></details>
          ) : null}
        </Card>
      )) : decision.current_run_id ? (
        error ? <button type="button" className="secondary" onClick={() => { setError(null); load().catch(setError); }}>Retry loading the dossier</button>
          : <p className="muted">Loading dossier…</p>
      ) : <p className="muted">No dossier yet: the decision has no valid run.</p>}
    </div>
  );
}
