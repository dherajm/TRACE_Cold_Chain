// Decision dossier presentation and existing approval actions. Server guards remain authoritative.

import { useCallback, useEffect, useState } from "react";

import type { Basis, DecisionRecord, Dossier, DossierSection, MaterialClaim, Role, Source, TracedValue } from "../api/types";
import { BasisLabel, Card, ErrorBanner, Value } from "../components/common";
import { canApprove, canRejectOrExecute } from "../lib/rules";
import { formatRaw } from "../lib/format";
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
      setCandidate((selected) => selected || current.recommended_candidate_id || "");
    } else {
      setDossier(null);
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

  return (
    <DossierPresentation
      decision={decision}
      dossier={dossier}
      role={session?.role}
      candidate={candidate}
      comment={comment}
      reason={reason}
      error={error}
      onAudit={onAudit}
      onCandidateChange={setCandidate}
      onCommentChange={setComment}
      onReasonChange={setReason}
      onApprove={() => act(() => api.approve(decisionId, {
        candidate_id: candidate,
        dossier_version: dossier?.dossier_version ?? "",
        comment,
      }))}
      onReject={() => act(() => api.reject(decisionId, reason))}
      onExecute={() => act(() => api.execute(decisionId))}
    />
  );
}

interface DossierPresentationProps {
  decision: DecisionRecord;
  dossier: Dossier | null;
  role: Role | undefined;
  candidate: string;
  comment: string;
  reason: string;
  error: unknown;
  onAudit: () => void;
  onCandidateChange: (candidate: string) => void;
  onCommentChange: (comment: string) => void;
  onReasonChange: (reason: string) => void;
  onApprove: () => void;
  onReject: () => void;
  onExecute: () => void;
}

/** Presentational view exported for focused, state-by-state rendering tests. */
export function DossierPresentation({
  decision, dossier, role, candidate, comment, reason, error, onAudit, onCandidateChange, onCommentChange,
  onReasonChange, onApprove, onReject, onExecute,
}: DossierPresentationProps) {
  const sections = dossier?.sections ?? [];
  const section = (number: number) => sections.find((item) => item.number === number);
  const factsSection = section(1);
  const evidenceSection = section(2);
  const impactSection = section(3);
  const optionsSection = section(4);
  const complianceSection = section(5);
  const recommendationSection = section(6);
  const approvalSection = section(9);
  const assumptionsSection = section(8);
  const candidateRows = readCandidateRows(optionsSection?.content.candidates);
  const recommendedId = dossier?.recommended_candidate_id ?? null;
  const recommendedRow = candidateRows.find((row) => row.candidate_id === recommendedId);
  const recommendedClaims = optionsSection?.claims ?? [];
  const recommendationRank = candidateClaim(recommendedClaims, recommendedId, "rank");
  const recommendationArrival = candidateClaim(recommendedClaims, recommendedId, "arrival day");
  const recommendationQuantity = candidateClaim(recommendedClaims, recommendedId, "quantity");
  const recommendationEligibility = complianceState(complianceSection, recommendedId, recommendedRow);
  const recommendationRules = ruleClaims(complianceSection, recommendedId);
  const baselineArrival = claimStarting(impactSection, "Current-plan arrival:");
  const rationale = readString(recommendationSection?.content.rationale);
  const scenarioType = readString(factsSection?.content.scenario_type);
  const scenarioSubtype = readString(factsSection?.content.scenario_subtype);
  const simulatedNotice = readString(assumptionsSection?.content.simulated_data_notice);
  const dossierVersion = dossier?.dossier_version ?? decision.current_dossier_version;
  const selectedCandidate = candidate || recommendedId || "";
  const approvalActionsAllowed = canRejectOrExecute(role, decision);
  const approvalAllowed = canApprove(role, decision, dossier, selectedCandidate);
  const acknowledgements = readStrings(approvalSection?.content.required_acknowledgements);
  const technicalSections = sections.filter((item) => ![1, 2, 3, 4, 5, 6, 9].includes(item.number));

  return (
    <div className="stack dossier-screen">
      <header className="dossier-heading">
        <div className="dossier-heading-copy">
          <p className="eyebrow">DECISION RECORD · HUMAN REVIEW</p>
          <h1>Decision dossier</h1>
          <p className="muted">A concise view of the disruption, recommended recovery and approval record.</p>
          <div className="dossier-header-meta">
          <span><small>Decision / scenario</small><strong>{decision.decision_id}</strong></span>
            <span><small>Status</small><strong className={`decision-state state-${decision.state.toLowerCase()}`}>{decision.state.replace(/_/g, " ")}</strong></span>
            <span className="dossier-version-meta"><small>Dossier version</small><code title={dossierVersion ?? "Not available"}>{dossierVersion ?? "Not available"}</code></span>
          </div>
        </div>
        <button type="button" className="secondary dossier-audit-button" onClick={onAudit}>View audit history</button>
      </header>

      <ErrorBanner error={error} />

      {dossier ? <>
        <section className={`dossier-recommendation-hero ${recommendedId ? "has-recommendation" : "no-recommendation"}`} aria-labelledby="dossier-recommendation-title">
          <div className="dossier-recommendation-main">
            <div className="dossier-recommendation-kicker">
              <span className="eyebrow">FINAL RECOMMENDATION</span>
              {recommendedId ? <span className="dossier-recommended-tag">Highest-ranked compliant option</span> : null}
            </div>
            <h2 id="dossier-recommendation-title">{recommendedId ?? "No eligible recommendation"}</h2>
            {recommendedRow ? <p className="dossier-option-type">{humanize(readString(recommendedRow.candidate_kind) ?? "Option type unavailable")}</p> : null}
            <div className="dossier-recommendation-metrics">
              <RecommendationMetric label="Quantity" claim={recommendationQuantity} missing={recommendedRow ? "Not provided in dossier" : "—"} />
              <RecommendationMetric label="Expected arrival" claim={recommendationArrival} missing="Not provided in dossier" />
              <RecommendationMetric label="Performance rank" claim={recommendationRank} missing="Not ranked" />
              <div className="dossier-recommendation-metric">
                <span>Compliance eligibility</span>
                <strong className={eligibilityClass(recommendationEligibility)}>{eligibilityText(recommendationEligibility)}</strong>
                <small>{ruleCountText(recommendationRules)}</small>
              </div>
            </div>
          </div>
          <div className="dossier-rationale">
            <span className="dossier-rationale-label">Why TRACE selected this option</span>
            <p>{rationale ?? "The dossier does not provide a recommendation rationale."}</p>
            <small>Performance rank and compliance eligibility are separate. TRACE selects the highest-ranked compliant candidate.</small>
            {recommendationSection ? <details className="dossier-rationale-details">
              <summary>Recommendation claim and source details</summary>
              <ClaimList claims={recommendationSection.claims} />
              <ContentBlock content={recommendationSection.content} />
            </details> : null}
          </div>
        </section>

        <Card title="Shipment impact">
          <p className="dossier-section-intro">Baseline shipment exposure before recovery is applied. The selected recovery arrival is shown above.</p>
          <div className="dossier-impact-grid">
            <ImpactMetric label="Expected arrival" claim={baselineArrival} missing="Not provided in dossier" />
            <ImpactMetric label="Days of inventory cover" claim={claimStarting(impactSection, "Days of cover:")} />
            <ImpactMetric label="Safety-stock breach day" claim={claimStarting(impactSection, "Safety-stock breach day:")} />
            <ImpactMetric label="Projected stock-out day" claim={claimStarting(impactSection, "Stock-out day:")} />
            <ImpactMetric label="Unmet demand before arrival" claim={claimStarting(impactSection, "Unmet demand before arrival:")} />
            <ImpactMetric label="Extra units to avoid stock-out" claim={claimStarting(impactSection, "Extra units to avoid a stock-out:")} />
          </div>
          <details className="dossier-inline-details">
            <summary>Detailed calculations, all impact metrics and provenance</summary>
            {impactSection ? <>
              <ClaimList claims={impactSection.claims} />
              <ContentBlock content={impactSection.content} />
            </> : <p className="muted">Baseline impact is not available in this dossier.</p>}
          </details>
        </Card>

        <div id="dossier-recovery-options" className="dossier-section-anchor">
          <Card title="Recovery option comparison">
            <p className="dossier-section-intro">Operational performance rank orders outcomes. Compliance eligibility is assessed separately below.</p>
            {candidateRows.length ? <div className="dossier-candidate-grid">
            {candidateRows.map((row) => (
              <CandidateCard
                key={row.candidate_id}
                row={row}
                optionsSection={optionsSection}
                complianceSection={complianceSection}
                isRecommended={row.candidate_id === recommendedId}
              />
            ))}
            </div> : <p className="dossier-empty-state">{optionsSection?.not_available_reason ?? "No recovery candidates are listed in this dossier."}</p>}
            {optionsSection ? <RecoveryNotes section={optionsSection} /> : null}
          </Card>
        </div>

        <Card title="Compliance assessment">
          <p className="dossier-section-intro">Each option is checked against the registered compliance rules. A higher performance rank does not make an ineligible option approvable.</p>
          {candidateRows.length ? <div className="dossier-compliance-grid">
            {candidateRows.map((row) => <CandidateComplianceCard key={row.candidate_id} row={row} section={complianceSection} />)}
          </div> : <p className="dossier-empty-state">Compliance findings are not available without evaluated candidates.</p>}
          {complianceSection ? <CompliancePackDetails section={complianceSection} /> : null}
        </Card>

        <Card title="Disruption facts and assumptions">
          <p className="dossier-section-intro">Planner-provided and derived inputs, grouped by their operational purpose.</p>
          {scenarioType ? <div className="dossier-classification">
            <span>Disruption type</span><strong>{humanize(scenarioType)}{scenarioSubtype ? ` · ${humanize(scenarioSubtype)}` : ""}</strong>
          </div> : null}
          {factsSection ? <FactGroups section={factsSection} assumptionsSection={assumptionsSection} />
            : <p className="muted">Disruption facts are not available in this dossier.</p>}
          {simulatedNotice ? <p className="dossier-simulated-notice">{simulatedNotice}</p> : null}
        </Card>

        <section className="card dossier-appendix">
          <header className="card-head"><div><h2>Evidence and technical details</h2><p className="muted small">Evidence records, limitations, alternative notes and audit material remain available here.</p></div></header>
          {evidenceSection ? <EvidenceSummary section={evidenceSection} /> : <p className="muted">Evidence data is not available in this dossier.</p>}
          <div className="dossier-appendix-list">
            <details className="dossier-technical-section">
              <summary><span>Run and dossier metadata</span><small>Available</small></summary>
              <ContentBlock content={{ decision_id: decision.decision_id, run_id: dossier.run_id, variant_id: dossier.variant_id,
                generated_at: dossier.generated_at, dossier_version: dossier.dossier_version, simulated_notice: dossier.simulated_notice }} />
            </details>
            {technicalSections.map((item) => <TechnicalSection key={item.number} section={item}
              contentOverride={item.number === 8 ? omitKeys(item.content, ["user_assumptions", "unknown_inputs", "simulated_data_notice"]) : undefined} />)}
          </div>
        </section>
      </> : decision.current_run_id ? (
        <Card title="Decision summary"><p className="muted">Loading dossier…</p></Card>
      ) : <Card title="Decision summary"><p className="muted">No dossier is available because this decision has no valid run.</p></Card>}

      <ApprovalPanel
        decision={decision}
        dossier={dossier}
        role={role}
        selectedCandidate={selectedCandidate}
        comment={comment}
        reason={reason}
        dossierVersion={dossierVersion}
        acknowledgements={acknowledgements}
        approvable={approvalAllowed}
        actionsAllowed={approvalActionsAllowed}
        onCandidateChange={onCandidateChange}
        onCommentChange={onCommentChange}
        onReasonChange={onReasonChange}
        onApprove={onApprove}
        onReject={onReject}
        onExecute={onExecute}
      />
    </div>
  );
}

function RecommendationMetric({ label, claim, missing }: { label: string; claim?: MaterialClaim; missing: string }) {
  return <div className="dossier-recommendation-metric"><span>{label}</span>
    {claim?.value ? <ClaimValue claim={claim} /> : <strong>{missing}</strong>}
  </div>;
}

function ImpactMetric({ label, claim, missing = "Not available in dossier" }: { label: string; claim?: MaterialClaim; missing?: string }) {
  return <article className={`dossier-impact-metric ${claim?.basis === "unknown" ? "is-unknown" : ""}`}>
    <span>{label}</span>
    {claim?.value ? <ClaimValue claim={claim} /> : <strong className="dossier-missing-value">{missing}</strong>}
  </article>;
}

const FACT_GROUPS: { title: string; fields: string[] }[] = [
  { title: "Shipment information", fields: ["affected_shipment_id", "product_id", "regulatory_profile"] },
  { title: "Inventory assumptions", fields: ["opening_inventory", "daily_demand", "safety_stock", "scheduled_receipts"] },
  { title: "Arrival and disruption details", fields: ["original_arrival_day", "new_arrival_day", "delay_days", "disruptions"] },
  { title: "Recovery options summary", fields: ["candidate_options"] },
];

function FactGroups({ section, assumptionsSection }: { section: DossierSection; assumptionsSection?: DossierSection }) {
  const facts = readRecords(section.content.facts);
  const names = facts.map((fact) => readString(fact.name)).filter((name): name is string => name !== null);
  const known = new Set<string>();
  return <div className="dossier-fact-groups">
    {FACT_GROUPS.map((group) => {
      const fields = group.fields.filter((name) => names.includes(name));
      fields.forEach((name) => known.add(name));
      if (!fields.length) return null;
      return <section className="dossier-fact-group" key={group.title}>
        <h3>{group.title}</h3>
        <FactList section={section} fields={fields} />
      </section>;
    })}
    {names.some((name) => !known.has(name)) ? <section className="dossier-fact-group">
      <h3>Other supplied details</h3>
      <FactList section={section} fields={names.filter((name) => !known.has(name))} />
    </section> : null}
    {assumptionsSection ? <AssumptionsSummary section={assumptionsSection} /> : null}
    {!facts.length ? <p className="muted">No confirmed disruption facts are listed in this dossier.</p> : null}
  </div>;
}

function FactList({ section, fields }: { section: DossierSection; fields: string[] }) {
  const facts = readRecords(section.content.facts);
  const claims = new Map(section.claims.map((claim) => [claim.claim_id, claim]));
  return <div className="dossier-fact-list">{facts.filter((fact) => fields.includes(readString(fact.name) ?? "")).map((fact, index) => {
    const name = readString(fact.name) ?? `Fact ${index + 1}`;
    const factId = readString(fact.fact_id);
    const claimId = readString(fact.claim_id);
    const claim = claimId ? claims.get(claimId) : undefined;
    const unit = readString(fact.unit);
    const basis = claim?.basis ?? readBasis(fact.basis);
    const source = claim?.source ?? readSource(fact.source);
    return <article className="dossier-fact" key={factId ?? name}>
      <div className="dossier-fact-copy">
        <strong>{humanize(name)}</strong>
        {name === "candidate_options" ? <CandidateOptionsSummary fact={fact} /> : claim?.value ? <ClaimValue claim={claim} /> : fact.value !== undefined
          ? <span className="dossier-fact-value">{formatRaw(fact.value, unit)}</span>
          : <span className="dossier-missing-value">Not available in dossier</span>}
        <ProvenanceLabels basis={basis} source={source} />
      </div>
      <details className="dossier-fact-technical">
        <summary>Technical details</summary>
        <dl><dt>Field</dt><dd><code>{name}</code></dd>
          {factId ? <><dt>Fact ID</dt><dd><code>{factId}</code></dd></> : null}
          {unit ? <><dt>Unit</dt><dd>{unit}</dd></> : null}
        </dl>
        {name === "candidate_options" && fact.value !== undefined ? <ContentBlock content={fact.value} /> : null}
        {claim ? <ClaimLineage claim={claim} /> : null}
      </details>
    </article>;
  })}</div>;
}

function CandidateOptionsSummary({ fact }: { fact: Record<string, unknown> }) {
  const options = readRecords(fact.value);
  const ids = options.map((option) => readString(option.option_id) ?? readString(option.candidate_id)).filter((id): id is string => id !== null);
  return <div className="dossier-fact-value">
    {options.length ? <>{options.length} options · {ids.join(", ") || "Identifiers unavailable"}</> : "Options are recorded in technical details"}
  </div>;
}

function AssumptionsSummary({ section }: { section: DossierSection }) {
  const values = Object.entries(section.content).filter(([key]) => key !== "simulated_data_notice");
  return <section className="dossier-fact-group dossier-assumptions">
    <h3>Assumptions, uncertainties and limitations</h3>
    {!section.available ? <p className="muted">{section.not_available_reason ?? "Not available"}</p> : null}
    {values.length ? <ContentBlock content={Object.fromEntries(values)} /> : <p className="muted">No additional assumptions are recorded.</p>}
    {section.claims.length ? <ClaimList claims={section.claims} /> : null}
  </section>;
}

function RecoveryNotes({ section }: { section: DossierSection }) {
  const noteKeys = ["transport_note", "cost_note", "unavailable_modes"];
  const notes = noteKeys.filter((key) => section.content[key] !== undefined && section.content[key] !== null)
    .map((key) => [key, section.content[key]] as const);
  return <details className="dossier-inline-details">
    <summary>Recovery constraints and unavailable modes</summary>
    {!section.available ? <p className="muted">{section.not_available_reason ?? "Recovery option details are unavailable."}</p> : null}
    {notes.length ? <ContentBlock content={Object.fromEntries(notes)} /> : <p className="muted">No additional recovery constraints are recorded.</p>}
  </details>;
}

function CandidateComplianceCard({ row, section }: { row: Record<string, unknown>; section?: DossierSection }) {
  const candidateId = readString(row.candidate_id) ?? "Candidate";
  const findings = ruleClaims(section, candidateId);
  const eligible = complianceState(section, candidateId, row);
  return <article className={`dossier-compliance-card ${eligible === false ? "is-failed" : ""}`}>
    <header><strong>{candidateId}</strong><span className={`dossier-eligibility ${eligibilityClass(eligible)}`}>{eligibilityText(eligible)}</span>
      <small>{ruleCountText(findings)}</small></header>
    {findings.filter((finding) => finding.text.startsWith(`${candidateId} fails `)).map((finding) => (
      <div className="dossier-candidate-warning" key={finding.claim_id}><strong>{finding.text}</strong><ProvenanceLabels basis={finding.basis} source={finding.source} /></div>
    ))}
    <details open={eligible === false} className="dossier-candidate-details">
      <summary>{eligible === false ? "All findings · failed rules shown" : "All compliance findings"}</summary>
      {findings.length ? <ClaimList claims={findings} /> : <p className="muted">No individual rule findings are included.</p>}
    </details>
  </article>;
}

function CompliancePackDetails({ section }: { section: DossierSection }) {
  const summaryClaims = section.claims.filter((claim) => !claim.text.includes(" passes ") && !claim.text.includes(" fails "));
  return <details className="dossier-inline-details">
    <summary>Compliance pack and complete assessment record</summary>
    {!section.available ? <p className="muted">{section.not_available_reason ?? "Compliance details are unavailable."}</p> : null}
    {summaryClaims.length ? <ClaimList claims={summaryClaims} /> : null}
    {Object.keys(section.content).length ? <ContentBlock content={section.content} /> : null}
  </details>;
}

function EvidenceSummary({ section }: { section: DossierSection }) {
  const records = readRecords(section.content.records);
  return <div className="dossier-evidence-summary">
    {!section.available ? <p className="muted">{section.not_available_reason ?? "Evidence is not available."}</p> : null}
    {section.claims.length ? <ClaimList claims={section.claims} /> : null}
    {records.length ? <ul className="dossier-evidence-list">{records.map((record, index) => (
      <li key={readString(record.evidence_id) ?? index}>
        <strong>{readString(record.title) ?? readString(record.evidence_id) ?? `Evidence ${index + 1}`}</strong>
        {readString(record.description) ? <p>{readString(record.description)}</p> : null}
        <ProvenanceLabels basis={readBasis(record.basis)} source={readSource(record.source)} />
        <details className="dossier-nested-details"><summary>Evidence record details</summary><ContentBlock content={record} /></details>
      </li>
    ))}</ul> : !section.claims.length ? <p className="muted">No evidence records are attached.</p> : null}
    {Object.keys(section.content).some((key) => key !== "records") ? <details className="dossier-inline-details">
      <summary>Evidence reference data</summary><ContentBlock content={omitKeys(section.content, ["records"])} />
    </details> : null}
  </div>;
}

function omitKeys(content: Record<string, unknown>, keys: string[]): Record<string, unknown> {
  return Object.fromEntries(Object.entries(content).filter(([key]) => !keys.includes(key)));
}

function CandidateCard({ row, optionsSection, complianceSection, isRecommended }: {
  row: Record<string, unknown>;
  optionsSection?: DossierSection;
  complianceSection?: DossierSection;
  isRecommended: boolean;
}) {
  const candidateId = readString(row.candidate_id) ?? "Candidate";
  const claims = optionsSection?.claims ?? [];
  const rank = candidateClaim(claims, candidateId, "rank");
  const arrival = candidateClaim(claims, candidateId, "arrival day");
  const unmet = candidateClaim(claims, candidateId, "unmet demand before arrival");
  const quantity = candidateClaim(claims, candidateId, "quantity");
  const cost = candidateClaim(claims, candidateId, "cost");
  const candidateFindings = ruleClaims(complianceSection, candidateId);
  const eligible = complianceState(complianceSection, candidateId, row);
  const failureReason = readString(row.cost_not_available_reason);
  const allCandidateClaims = claims.filter((claim) => claim.text.startsWith(`${candidateId} `));

  return <article className={`dossier-candidate ${isRecommended ? "is-recommended" : ""} ${eligible === false ? "is-ineligible" : ""}`}>
    <header className="dossier-candidate-header">
      <div><span className="dossier-candidate-id">{candidateId}</span>
        <span className="dossier-option-type">{humanize(readString(row.candidate_kind) ?? "Option type unavailable")}</span></div>
      <div className="dossier-candidate-tags">
        {isRecommended ? <span className="dossier-recommended-tag">Final recommendation</span> : null}
        <span className={`dossier-eligibility ${eligibilityClass(eligible)}`}>{eligibilityText(eligible)}</span>
      </div>
    </header>
    <div className="dossier-candidate-metrics">
      <CandidateMetric label="Performance rank" claim={rank} missing="Not ranked" />
      <CandidateMetric label="Arrival" claim={arrival} missing="Not provided" />
      <CandidateMetric label="Unmet demand" claim={unmet} missing="Not provided" />
      <CandidateMetric label="Quantity" claim={quantity} missing="Not provided" />
      <div className="dossier-candidate-metric"><span>Cost</span>
        {cost?.value ? <ClaimValue claim={cost} /> : <><strong>Not available</strong>{failureReason ? <small>{failureReason}</small> : null}</>}
      </div>
      <div className="dossier-candidate-metric"><span>Compliance rules</span>
        <strong>{ruleCountText(candidateFindings)}</strong>
      </div>
    </div>
    {candidateFindings.some((claim) => claim.text.startsWith(`${candidateId} fails `)) ? (
      <p className="dossier-candidate-warning" role="status">This option is not compliance-eligible. Review the failed rule findings below.</p>
    ) : null}
    <details className="dossier-candidate-details" open={eligible === false}>
      <summary>{eligible === false ? "Failed rules and compliance evidence" : "Compliance findings and option details"}</summary>
      {candidateFindings.length ? <ClaimList claims={candidateFindings} /> : <p className="muted">No individual compliance findings are included.</p>}
      {allCandidateClaims.length ? <details className="dossier-nested-details">
        <summary>Technical option values and provenance</summary>
        <ClaimList claims={allCandidateClaims} />
        <ContentBlock content={row} />
      </details> : null}
    </details>
  </article>;
}

function CandidateMetric({ label, claim, missing }: { label: string; claim?: MaterialClaim; missing: string }) {
  return <div className="dossier-candidate-metric"><span>{label}</span>
    {claim?.value ? <ClaimValue claim={claim} /> : <strong>{missing}</strong>}
  </div>;
}

function ApprovalPanel({ decision, dossier, role, selectedCandidate, comment, reason, dossierVersion, acknowledgements,
  approvable, actionsAllowed, onCandidateChange, onCommentChange, onReasonChange, onApprove, onReject, onExecute,
}: {
  decision: DecisionRecord;
  dossier: Dossier | null;
  role: Role | undefined;
  selectedCandidate: string;
  comment: string;
  reason: string;
  dossierVersion: string | null;
  acknowledgements: string[];
  approvable: boolean;
  actionsAllowed: { reject: boolean; execute: boolean };
  onCandidateChange: (candidate: string) => void;
  onCommentChange: (comment: string) => void;
  onReasonChange: (reason: string) => void;
  onApprove: () => void;
  onReject: () => void;
  onExecute: () => void;
}) {
  const pending = decision.state === "PENDING_APPROVAL";
  const recorded = decision.approval;
  const approvableCandidates = dossier?.approvable_candidate_ids ?? [];
  const currentApprovalState = decision.state === "EXECUTED_SIMULATED" && recorded ? "Approved · executed"
    : decision.state === "APPROVED" && recorded ? "Approved"
      : pending ? "Awaiting approver" : decision.state.replace(/_/g, " ");

  return <section className="card dossier-approval-card" aria-labelledby="dossier-approval-title">
    <header className="card-head dossier-approval-heading">
      <div><p className="eyebrow">HUMAN REVIEW</p><h2 id="dossier-approval-title">Human approval</h2>
        <p className="muted small">Approval and simulated execution are separate recorded actions.</p></div>
      <span className={`dossier-approval-state ${pending ? "is-pending" : recorded ? "is-recorded" : ""}`}>{currentApprovalState}</span>
    </header>
    <div className="dossier-approval-context">
      <span>Required role<strong>{dossier?.required_role === "approver" ? "Approver" : "Not available"}</strong></span>
      <span>Selected candidate<strong>{recorded?.candidate_id ?? (selectedCandidate || "Not selected")}</strong></span>
      <span>Dossier version<strong><code>{recorded?.dossier_version ?? dossierVersion ?? "Not available"}</code></strong></span>
    </div>
    {recorded ? <div className="dossier-recorded-approval" role="status">
      <strong>Approval recorded</strong><span>{recorded.candidate_id} · audit entry #{recorded.audit_id}</span>
      <small>Recorded against dossier version <code>{recorded.dossier_version}</code>.</small>
    </div> : null}
    {decision.rejection ? <div className="dossier-recorded-rejection" role="status">
      Rejection recorded · audit entry #{decision.rejection.audit_id}
    </div> : null}
    {decision.execution ? <div className="dossier-recorded-execution" role="status">
      <strong>Simulated execution recorded</strong>
      <span>By {decision.execution.executed_by} · {decision.execution.executed_at} · {decision.execution.source.toUpperCase()}</span>
    </div> : null}

    {pending && role === "approver" ? <div className="dossier-approval-form">
      <label htmlFor="approval-candidate">Candidate to approve
        <select id="approval-candidate" value={selectedCandidate} onChange={(event) => onCandidateChange(event.target.value)}>
          {approvableCandidates.map((id) => <option key={id} value={id}>{id}{id === dossier?.recommended_candidate_id ? " · recommended" : ""}</option>)}
        </select>
      </label>
      <label htmlFor="approval-comment">Approval comment <span className="muted small">Optional</span>
        <input id="approval-comment" placeholder="Add a comment" value={comment} onChange={(event) => onCommentChange(event.target.value)} />
      </label>
      <div className="dossier-approval-version"><span>You are approving</span><strong>{selectedCandidate || "No candidate selected"}</strong>
        <small>Dossier version <code>{dossierVersion ?? "Not available"}</code></small></div>
      <div className="dossier-approval-actions">
        <button type="button" disabled={!approvable} title={!approvable ? "Select an approvable candidate and current dossier version" : undefined} onClick={onApprove}>Approve decision</button>
        <label htmlFor="rejection-reason">Rejection reason
          <input id="rejection-reason" placeholder="Required to reject" value={reason} onChange={(event) => onReasonChange(event.target.value)} />
        </label>
        {actionsAllowed.reject ? <button type="button" className="danger" disabled={!reason.trim()} onClick={onReject}>Reject decision</button> : null}
      </div>
      {!approvable ? <p className="muted small">Approval is unavailable until an approvable candidate and current dossier version are selected.</p> : null}
    </div> : null}

    {pending && role !== "approver" ? <p className="dossier-role-notice" role="status">An approver must review this decision. Approval controls are available to the approver role.</p> : null}
    {acknowledgements.length ? <div className="dossier-acknowledgements"><strong>Required acknowledgements</strong><ul>{acknowledgements.map((item) => <li key={item}>{item}</li>)}</ul></div> : null}
    {actionsAllowed.execute ? <div className="dossier-execution-action">
      <div><strong>Ready for simulated execution</strong><p>Approval is recorded. Execution remains a separate action.</p></div>
      <button type="button" onClick={onExecute}>Execute (simulated)</button>
    </div> : null}
  </section>;
}

function TechnicalSection({ section, contentOverride }: {
  section: DossierSection;
  contentOverride?: Record<string, unknown>;
}) {
  const content = contentOverride ?? section.content;
  return <details className="dossier-technical-section">
    <summary><span>{section.number}. {section.title}</span><small>{section.available ? "Available" : "Not available"}</small></summary>
    {!section.available ? <p className="muted">{section.not_available_reason}</p> : null}
    {section.claims.length ? <ClaimList claims={section.claims} /> : null}
    {Object.keys(content).length ? <ContentBlock content={content} /> : null}
  </details>;
}

function ClaimList({ claims }: { claims: MaterialClaim[] }) {
  return <ul className="dossier-claim-list">{claims.map((claim) => {
    const failed = claim.text.includes(" fails ") || claim.text.includes("not compliant");
    return <li className={failed ? "is-failed" : ""} key={claim.claim_id}>
      <p>{claim.text}</p>
      <ProvenanceLabels basis={claim.basis} source={claim.source} />
      <ClaimLineage claim={claim} />
    </li>;
  })}</ul>;
}

function ClaimLineage({ claim }: { claim: MaterialClaim }) {
  return <details className="dossier-lineage">
    <summary>Source details</summary>
    <div><strong>Claim ID</strong><code>{claim.claim_id}</code></div>
    <div><strong>References and supporting inputs</strong>
      <pre>{JSON.stringify({ value: claim.value, supporting_inputs: claim.supporting_inputs, references: claim.references }, null, 2)}</pre>
    </div>
  </details>;
}

function ContentBlock({ content }: { content: unknown }) {
  return <pre className="dossier-content-block">{JSON.stringify(content, null, 2)}</pre>;
}

function ClaimValue({ claim }: { claim: MaterialClaim }) {
  return <span className="dossier-value"><Value value={claim.value as TracedValue} duration={claim.kind === "duration"} />
    <SourceLabel source={claim.source} /></span>;
}

function ProvenanceLabels({ basis, source }: { basis: Basis | null; source: Source | null }) {
  return <span className="dossier-provenance">
    {basis ? <BasisLabel basis={basis} /> : <span className="dossier-provenance-missing">Basis unavailable</span>}
    {source ? <SourceLabel source={source} /> : <span className="dossier-provenance-missing">Source unavailable</span>}
  </span>;
}

function SourceLabel({ source }: { source: Source }) {
  return <span className="dossier-source-label">Source · {humanize(source)}</span>;
}

function claimStarting(section: DossierSection | undefined, prefix: string): MaterialClaim | undefined {
  return section?.claims.find((claim) => claim.text.startsWith(prefix));
}

function candidateClaim(claims: MaterialClaim[], candidateId: string | null, label: string): MaterialClaim | undefined {
  return candidateId ? claims.find((claim) => claim.text.startsWith(`${candidateId} ${label}:`)) : undefined;
}

function ruleClaims(section: DossierSection | undefined, candidateId: string | null): MaterialClaim[] {
  if (!candidateId) return [];
  return (section?.claims ?? []).filter((claim) => claim.text.startsWith(`${candidateId} passes `) || claim.text.startsWith(`${candidateId} fails `));
}

function complianceState(section: DossierSection | undefined, candidateId: string | null, row?: Record<string, unknown>): boolean | null {
  if (!candidateId) return null;
  const summary = section?.claims.find((claim) => claim.text === `${candidateId} is compliant` || claim.text === `${candidateId} is not compliant`);
  if (typeof summary?.value?.value === "boolean") return summary.value.value;
  const status = readString(row?.compliance_status);
  if (status === "compliant") return true;
  if (status === "non_compliant" || status === "not_compliant") return false;
  return null;
}

function ruleCountText(claims: MaterialClaim[]): string {
  if (!claims.length) return "Rule findings unavailable";
  const passed = claims.filter((claim) => claim.text.includes(" passes ")).length;
  return `${passed}/${claims.length} rules passed`;
}

function eligibilityClass(eligible: boolean | null): string {
  return eligible === true ? "is-eligible" : eligible === false ? "is-ineligible" : "is-unknown";
}

function eligibilityText(eligible: boolean | null): string {
  return eligible === true ? "Eligible" : eligible === false ? "Not compliant" : "Not evaluated";
}

function readBasis(value: unknown): Basis | null {
  const allowed: Basis[] = ["user_provided", "verified_evidence", "unverified_evidence", "assumption", "simulated", "derived", "unknown"];
  return typeof value === "string" && allowed.includes(value as Basis) ? value as Basis : null;
}

function readSource(value: unknown): Source | null {
  const allowed: Source[] = ["simulated", "user_input", "sap_hana_cloud", "sap_genai_hub", "trace_workflow"];
  return typeof value === "string" && allowed.includes(value as Source) ? value as Source : null;
}

function readRecords(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.filter((item): item is Record<string, unknown> => isRecord(item)) : [];
}

function readCandidateRows(value: unknown): (Record<string, unknown> & { candidate_id: string })[] {
  return readRecords(value).filter((row): row is Record<string, unknown> & { candidate_id: string } =>
    typeof row.candidate_id === "string");
}

function readStrings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function readString(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function humanize(value: string): string {
  return value.replace(/_/g, " ").replace(/\b\w/g, (character) => character.toUpperCase()).replace(/\bId\b/g, "ID");
}
