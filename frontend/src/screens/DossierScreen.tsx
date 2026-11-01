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
  const sectionByNumber = Object.fromEntries((dossier?.sections ?? []).map((section) => [section.number, section]));
  const summarySections = [sectionByNumber[1], sectionByNumber[3]].filter((section) => section?.claims.length);
  const recommendationSection = sectionByNumber[6];
  const complianceSection = sectionByNumber[5];

  return (
    <div className="stack dossier-screen">
      <header className="dossier-heading">
        <div><p className="eyebrow">DECISION RECORD · HUMAN REVIEW</p><h1>Decision dossier</h1>
          <p className="muted">Review the available evidence, recommendation, compliance outcomes, and approval status.</p></div>
        <button type="button" className="secondary" onClick={onAudit}>View audit history</button>
      </header>
      <Card title={`Decision ${decisionId}`}>
        <div className="dossier-status-row">
          <span className={`decision-state state-${decision.state.toLowerCase()}`}>{decision.state.replace(/_/g, " ")}</span>
          {decision.approval ? <> · approved <strong>{decision.approval.candidate_id}</strong></> : null}
          {decision.execution ? <> · executed (simulated) by {decision.execution.executed_by}</> : null}
        </div>
        {dossier ? <p className="muted small dossier-version">Dossier version <code>{dossier.dossier_version}</code></p> : null}
        {dossier ? <div className="decision-brief">
          {summarySections.map((section) => (
            <section className="brief-panel" key={section.number}>
              <h3>{section.number === 1 ? "Disruption facts" : section.title}</h3>
              <ul className="claims">{section.claims.map((claim) => (
                <li key={claim.claim_id}>{claim.text} <BasisLabel basis={claim.basis} />
                  {claim.source === "simulated" ? <span className="badge badge-simulated small">SIMULATED</span> : null}</li>
              ))}</ul>
            </section>
          ))}
          {recommendationSection?.claims.length ? (
            <section className="brief-panel recommendation-brief">
              <h3>Recommended recovery option</h3>
              <ul className="claims">{recommendationSection.claims.map((claim) => (
                <li key={claim.claim_id}>{claim.text} <BasisLabel basis={claim.basis} />
                  {claim.source === "simulated" ? <span className="badge badge-simulated small">SIMULATED</span> : null}</li>
              ))}</ul>
            </section>
          ) : null}
          {complianceSection?.claims.length ? (
            <section className="brief-panel compliance-brief">
              <h3>Compliance at a glance</h3>
              <ul className="claims compliance-claims">{complianceSection.claims.map((claim) => (
                <li key={claim.claim_id} className={claim.text.includes(" fails ") || claim.text.includes("not compliant") ? "claim-fail" : claim.text.includes(" passes ") || claim.text.includes("is compliant") ? "claim-pass" : ""}>
                  {claim.text} <BasisLabel basis={claim.basis} />
                  {claim.source === "simulated" ? <span className="badge badge-simulated small">SIMULATED</span> : null}
                </li>
              ))}</ul>
            </section>
          ) : null}
        </div> : null}
      </Card>
      <Card title="Human approval" >
        <div className="approval-requirements">
          <span className="approval-role">Required role <strong>Approver</strong></span>
          <span className="muted small">Approval is limited to candidates listed as approvable in this dossier and its current version.</span>
        </div>
        {decision.state === "PENDING_APPROVAL" ? (
          <div className="approval dossier-approval">
            <label>Candidate
              <select value={candidate} onChange={(e) => setCandidate(e.target.value)}>
                {(dossier?.approvable_candidate_ids ?? []).map((id) => <option key={id} value={id}>{id}{id === dossier?.recommended_candidate_id ? " (recommended)" : ""}</option>)}
              </select>
            </label>
            <label>Approval comment <span className="muted small">Optional</span>
              <input placeholder="Add a comment" value={comment} onChange={(e) => setComment(e.target.value)} />
            </label>
            <button type="button" disabled={!approvable} title={session?.role !== "approver" ? "Only an approver can approve" : ""}
                    onClick={() => act(() => api.approve(decisionId, { candidate_id: candidate,
                                                                    dossier_version: dossier?.dossier_version ?? "", comment }))}>
              Approve</button>
            <label>Rejection reason
              <input placeholder="Required to reject" value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
            <button type="button" className="danger" disabled={!allowed.reject || !reason.trim()}
                    onClick={() => act(() => api.reject(decisionId, reason))}>Reject</button>
          </div>
        ) : null}
        {allowed.execute ? (
          <div className="execution-action"><p className="muted small">This records a simulated execution for the approved decision.</p>
            <button type="button" onClick={() => act(() => api.execute(decisionId))}>Execute (simulated)</button></div>
        ) : null}
        {session?.role !== "approver" ? <p className="role-notice">Signed in as a planner. Approval actions need an approver.</p> : null}
        {session?.role === "approver" && decision.state === "PENDING_APPROVAL" && !approvable ?
          <p className="muted small">Approval is unavailable until a valid approvable candidate and current dossier version are selected.</p> : null}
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
