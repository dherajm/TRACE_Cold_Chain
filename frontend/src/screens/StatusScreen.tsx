// Disruption monitoring (Phase 5 batch 2; FR-UI-04 to FR-UI-06): the decision's state, the scenario facts with
// their bases, missing inputs, clarification questions, the coverage outcome, evidence, and withdrawal.

import { useCallback, useEffect, useState, type ReactNode } from "react";

import type { AuditEntry, EvidenceRecord, Fact, Question, ScenarioView, Source } from "../api/types";
import { BasisLabel, Card, ErrorBanner } from "../components/common";
import { formatRaw, label } from "../lib/format";
import { lifecycleStages } from "../lib/lifecycle";
import { useSession } from "../session/SessionContext";

const EVIDENCE_TEMPLATE = {
  source_type: "carrier_advisory", source_reference: "", locator: null, locator_unavailable_reason: "printed notice",
  published_at: null, observed_at: null, claims: [{ statement: "", field: null, value: null, unit: null }],
  excerpt: null, limitations: "", supersedes: null,
};

const SHIPMENT_FIELDS: [string, string][] = [
  ["product_id", "Product"], ["affected_shipment_id", "Shipment ID"],
  ["opening_inventory", "Opening inventory"], ["daily_demand", "Daily demand"],
  ["safety_stock", "Safety stock"], ["new_arrival_day", "Expected arrival"],
];
const ARRIVAL_FIELDS = ["new_arrival_day", "expected_arrival_day", "current_arrival_day"];
const ASSUMPTION_FIELDS: [string, string][] = [
  ["regulatory_profile", "Regulatory profile"], ["current_route_profile_id", "Current route profile"],
  ["season", "Season"],
];

export function StatusScreen({ scenarioId, onWorkspace }: { scenarioId: string; onWorkspace: () => void }) {
  const { api } = useSession();
  const [view, setView] = useState<ScenarioView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [auditError, setAuditError] = useState<unknown>(null);
  const [evidence, setEvidence] = useState<EvidenceRecord[]>([]);
  const [evidenceText, setEvidenceText] = useState(JSON.stringify(EVIDENCE_TEMPLATE, null, 2));
  const [reason, setReason] = useState("");
  const [copiedId, setCopiedId] = useState(false);

  const load = useCallback(() => api.getScenario(scenarioId).then(setView).catch(setError), [api, scenarioId]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    api.audit(scenarioId).then(setAudit).catch(setAuditError);
  }, [api, scenarioId]);

  async function act(action: () => Promise<unknown>) {
    setError(null);
    try {
      const result = await action();
      if (result && typeof result === "object" && "decision" in result) setView(result as ScenarioView);
    } catch (caught) {
      setError(caught);
    }
  }

  async function copyScenarioId() {
    try {
      await navigator.clipboard.writeText(scenarioId);
      setCopiedId(true);
    } catch {
      setCopiedId(false);
    }
  }

  if (!view) return <><ErrorBanner error={error} /><p className="muted">Loading scenario…</p></>;
  const state = view.decision.state;
  const routed = view.decision.workspace_id !== null;
  const typeQuestion = view.questions.find((q) => q.target === "type_confirmation");
  const scenarioName = view.scenario_subtype ?? view.scenario_type;
  const lifecycle = lifecycleStages(state, audit);
  const shipmentFacts = SHIPMENT_FIELDS.slice(0, 5).flatMap(([name, title]) => {
    const fact = view.facts.find((item) => item.name === name);
    return fact ? [{ fact, title }] : [];
  });
  const arrivalFact = view.facts.find((item) => ARRIVAL_FIELDS.includes(item.name));
  if (arrivalFact) shipmentFacts.push({ fact: arrivalFact, title: "Expected arrival" });
  const assumptionFacts = ASSUMPTION_FIELDS.flatMap(([name, title]) => {
    const fact = view.facts.find((item) => item.name === name);
    return fact && (typeof fact.value !== "object" || fact.value === null) ? [{ fact, title }] : [];
  });

  return (
    <div className="stack disruption-screen">
      <header className="disruption-heading">
        <div><p className="eyebrow">TRACE · DISRUPTION MONITORING</p>
          <h1>{scenarioName ? label(scenarioName).replace(/\b\w/g, (character) => character.toUpperCase()) : "Disruption scenario"}</h1>
          <div className="scenario-metadata">
            <span>Scenario ID</span><code>{scenarioId}</code>
            <button className="scenario-id-copy" type="button" onClick={copyScenarioId}
                    aria-label={copiedId ? "Scenario ID copied" : "Copy scenario ID"}>
              {copiedId ? "Copied" : <><CopyIcon />Copy</>}
            </button>
          </div>
        </div>
        {routed ? <button className="workspace-primary-action" onClick={onWorkspace} type="button">Open workspace <span aria-hidden="true">→</span></button> : null}
      </header>

      <Card title="Decision lifecycle">
        <div className="lifecycle-scroll" tabIndex={0} aria-label="Horizontal decision lifecycle; scroll horizontally on smaller screens">
          <ol className="lifecycle-progress" aria-label={`Decision lifecycle, current state ${label(state.toLowerCase())}`}>
            {lifecycle.stages.map(({ label: stageLabel, status }, index) => (
              <li key={stageLabel} className={`lifecycle-stage ${status}`}
                  aria-current={status === "current" ? "step" : undefined}>
                <span className="stage-marker" aria-hidden="true"><StageMarker status={status} index={index} /></span>
                <span className="stage-name">{stageLabel}</span>
              </li>
            ))}
          </ol>
        </div>
        <p className="lifecycle-caption"><span>Persisted state</span> <strong>{label(state.toLowerCase())}</strong>
          <span className="muted"> · {view.scenario_type ? label(view.scenario_type) : "Scenario type not set"}</span>
        </p>
        {lifecycle.outcome ? <p className="lifecycle-outcome" role="status">{lifecycle.outcome}</p> : null}
        <LifecycleNextAction state={state} />
        {state === "COVERAGE_UNAVAILABLE" ? (
          <p className="warning">No registered analyzer covers this scenario. TRACE cannot assess it; withdraw it or change the input.</p>
        ) : null}
        <ErrorBanner error={error} />
        <ErrorBanner error={auditError} />
      </Card>

      <Card title="Shipment at a glance">
        {shipmentFacts.length ? <div className="shipment-glance-grid">
          {shipmentFacts.map(({ fact, title }) => <FactMetric key={fact.fact_id} fact={fact} title={title} />)}
        </div> : <p className="muted">No shipment summary fields are available for this scenario.</p>}
      </Card>

      <DataGaps data={view} assumptionFacts={assumptionFacts} />

      {view.conflicts.length ? <p className="warning data-gaps-alert" role="alert">
        Conflicting information is recorded for this scenario. Review it before relying on the recovery assessment.
      </p> : null}

      {view.missing_inputs.length || view.questions.length ? (
        <Card title="A few details to complete the picture">
          <p className="clarification-guidance">Answer the follow-up prompts below. TRACE will validate each answer through the existing scenario workflow.</p>
          {view.missing_inputs.length ? (
            <div className="clarification-missing"><span>Outstanding information</span>
              <ul>{view.missing_inputs.map((m) => <li key={m.input_name}><code>{m.input_name}</code></li>)}</ul>
            </div>
          ) : null}
          <div className="guided-clarifications">
            {typeQuestion ? <TypeQuestion question={typeQuestion} onAnswer={(t) =>
              act(() => api.clarify(scenarioId, { type_confirmation: { scenario_type: t } }))} /> : null}
            {view.questions.filter((q) => q.target !== "type_confirmation").map((q) => (
              <AnswerForm key={q.question_id} question={q} onAnswer={(answer) =>
                act(() => api.clarify(scenarioId, { answers: [answer] }))} />
            ))}
          </div>
        </Card>
      ) : null}

      <details className="technical-details">
        <summary><span><strong>Technical details &amp; source data</strong><small>Raw scenario facts, complete values, and provenance</small></span></summary>
        <Card title="Facts">
        <table>
          <thead><tr><th>Input</th><th>Value</th><th>Basis</th><th>Source</th><th>Entered by</th></tr></thead>
          <tbody>
            {view.facts.map((f) => (
              <tr key={f.fact_id}>
                <td><code>{f.name}</code></td>
                <td className={f.name === "candidate_options" ? "candidate-options-cell" : "clip"}>
                  {f.name === "candidate_options" ? <CandidateOptions value={f.value} /> : formatRaw(f.value, f.unit)}
                </td>
                <td><BasisLabel basis={f.basis} /></td>
                <td>{f.source}</td>
                <td>{f.extraction_method}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </Card>
      </details>

      <Card title="Evidence">
        <p className="muted">Evidence is never fetched automatically. Add a source and claim for a planner to review.</p>
        <details className="technical-details evidence-entry">
          <summary><span><strong>Record evidence</strong><small>Enter a structured evidence record</small></span></summary>
          <div className="evidence-entry-form">
            <label htmlFor="evidence-json">Evidence record (JSON)</label>
            <textarea id="evidence-json" className="json" rows={10} value={evidenceText}
                      onChange={(e) => setEvidenceText(e.target.value)} />
            <button type="button" onClick={() => act(async () => {
              const record = await api.addEvidence(scenarioId, JSON.parse(evidenceText));
              setEvidence((list) => [...list, record]);
            })}>Add evidence</button>
          </div>
        </details>
        <ul>
          {evidence.map((record) => (
            <li key={record.evidence_id}>
              <code>{record.evidence_id}</code> {record.source_reference} — {record.verification_status}
              {record.verification_status === "unverified" ? (
                <button className="secondary" type="button" onClick={() => act(async () => {
                  const verified = await api.verifyEvidence(record.evidence_id);
                  setEvidence((list) => list.map((r) => (r.evidence_id === verified.evidence_id ? verified : r)));
                })}>Mark verified</button>
              ) : null}
            </li>
          ))}
        </ul>
      </Card>

      {["RECEIVED", "NEEDS_CLARIFICATION", "COVERAGE_UNAVAILABLE", "DETECTED", "ASSESSED", "OPTIONS_GENERATED",
        "COMPLIANCE_CHECKED"].includes(state) ? (
        <Card title="Withdraw">
          <input placeholder="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className="secondary" type="button" disabled={!reason.trim()}
                  onClick={() => act(() => api.withdraw(scenarioId, reason))}>Withdraw scenario</button>
        </Card>
      ) : null}
    </div>
  );
}

function StageMarker({ status, index }: { status: "complete" | "current" | "upcoming"; index: number }) {
  if (status === "complete") return <>✓</>;
  if (status === "current") return <>•</>;
  if (index === 5) return <BadgeCheckIcon />;
  if (index === 6) return <PlayIcon />;
  return <>{index + 1}</>;
}

function CopyIcon() {
  return <svg className="scenario-copy-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <rect width="14" height="14" x="8" y="8" rx="2" />
    <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
  </svg>;
}

function BadgeCheckIcon() {
  return <svg className="stage-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M3.85 8.62a4 4 0 0 1 4.78-4.77 4 4 0 0 1 6.74 0 4 4 0 0 1 4.78 4.78 4 4 0 0 1 0 6.74 4 4 0 0 1-4.77 4.78 4 4 0 0 1-6.75 0 4 4 0 0 1-4.78-4.77 4 4 0 0 1 0-6.76Z" />
    <path d="m9 12 2 2 4-4" />
  </svg>;
}

function PlayIcon() {
  return <svg className="stage-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M5 5a2 2 0 0 1 3.05-1.71l11.5 6.99a2 2 0 0 1 0 3.42l-11.5 6.99A2 2 0 0 1 5 19z" />
  </svg>;
}

function LifecycleNextAction({ state }: { state: ScenarioView["decision"]["state"] }) {
  let title = "Assessment in progress";
  let message = "TRACE is recording the current decision state.";

  switch (state) {
    case "RECEIVED":
      title = "Scenario received";
      message = "Review any outstanding information below while TRACE checks scenario coverage.";
      break;
    case "NEEDS_CLARIFICATION":
      title = "Planner action required";
      message = "Provide the requested scenario details below so TRACE can continue the assessment.";
      break;
    case "COVERAGE_UNAVAILABLE":
      title = "Assessment unavailable";
      message = "No registered analyzer covers this scenario. No recovery recommendation was generated.";
      break;
    case "DETECTED":
    case "ASSESSED":
    case "OPTIONS_GENERATED":
    case "COMPLIANCE_CHECKED":
      title = "Assessment underway";
      message = `TRACE is at ${label(state.toLowerCase())}. The displayed stage reflects the persisted decision state.`;
      break;
    case "PENDING_APPROVAL":
      title = "Review recovery recommendation";
      message = "An authorised approver must review and approve or request changes.";
      break;
    case "APPROVED":
      title = "Approval recorded";
      message = "Approval is recorded. A separate sandbox execution action is available to an approver.";
      break;
    case "EXECUTED_SIMULATED":
      title = "Sandbox execution recorded";
      message = "TRACE recorded the sandbox action. No live logistics transaction was issued.";
      break;
    case "REJECTED":
      title = "Decision rejected";
      message = "The rejection is recorded. No execution was initiated.";
      break;
    case "WITHDRAWN":
      title = "Scenario withdrawn";
      message = "The withdrawal is recorded and the workflow is closed.";
      break;
  }

  return <div className={`lifecycle-next-action ${state === "PENDING_APPROVAL" ? "requires-action" : ""}`} role={state === "PENDING_APPROVAL" ? "status" : undefined}>
    <span className="eyebrow">{state === "PENDING_APPROVAL" ? "ACTION REQUIRED" : "NEXT ACTION"}</span>
    <div><strong>{title}</strong><p>{message}</p></div>
  </div>;
}

function DataGaps({ data, assumptionFacts }: { data: ScenarioView; assumptionFacts: { fact: Fact; title: string }[] }) {
  const missing = data.missing_inputs;
  const derived = data.facts.filter((fact) => fact.basis === "derived");
  const unverified = data.facts.filter((fact) => fact.basis === "unverified_evidence");
  const unavailable = data.facts.filter((fact) => fact.basis === "unknown");
  const count = missing.length + derived.length + unverified.length + unavailable.length + data.conflicts.length
    + assumptionFacts.length + data.questions.length;

  return <details className="data-gaps">
    <summary><span><strong>Data Gaps &amp; Assumptions</strong><small>Missing, derived, unverified or conflicting information</small></span>
      <span className="data-gaps-count" aria-label={`${count} recorded items`}>{count}</span></summary>
    <div className="data-gaps-content">
      {missing.length ? <DataGapGroup title="Missing information" count={missing.length}>
        <ul className="data-gaps-list">{missing.map((item) => <li key={item.input_name}>
          <strong>{label(item.input_name)}</strong><span>{item.reason}</span>
        </li>)}</ul>
      </DataGapGroup> : null}
      {derived.length ? <DataGapGroup title="Derived values" count={derived.length}>
        <FactGapList facts={derived} />
      </DataGapGroup> : null}
      {unverified.length ? <DataGapGroup title="Requires verification" count={unverified.length}>
        <FactGapList facts={unverified} />
      </DataGapGroup> : null}
      {unavailable.length ? <DataGapGroup title="Not available" count={unavailable.length}>
        <FactGapList facts={unavailable} />
      </DataGapGroup> : null}
      {data.conflicts.length ? <DataGapGroup title="Conflicting information" count={data.conflicts.length}>
        <ul className="data-gaps-list">{data.conflicts.map((item) => <li key={item.conflict_id}>
          <strong>{label(item.input_name)}</strong>
          <span>{item.values.map((entry) => `${formatRaw(entry.value)} · ${entry.basis.replace(/_/g, " ")}`).join(" / ")}</span>
        </li>)}</ul>
      </DataGapGroup> : null}
      {assumptionFacts.length ? <DataGapGroup title="Assumptions" count={assumptionFacts.length}>
        <div className="data-gaps-facts">{assumptionFacts.map(({ fact, title }) => <FactMetric key={fact.fact_id} fact={fact} title={title} compact />)}</div>
      </DataGapGroup> : null}
      {data.questions.length ? <DataGapGroup title="Additional planner requirements" count={data.questions.length}>
        <ul className="data-gaps-list">{data.questions.map((question) => <li key={question.question_id}>
          <strong>{question.prompt}</strong><span>{question.reason}</span>
        </li>)}</ul>
      </DataGapGroup> : null}
      {count === 0 ? <p className="muted small">No gaps, unverified values, conflicts or additional planner requirements are recorded.</p> : null}
    </div>
  </details>;
}

function DataGapGroup({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  return <section className="data-gaps-group"><h3>{title}<span>{count}</span></h3>{children}</section>;
}

function FactGapList({ facts }: { facts: Fact[] }) {
  return <ul className="data-gaps-list">{facts.map((fact) => <li key={fact.fact_id}>
    <strong>{label(fact.name)}</strong>
    <span>{formatRaw(fact.value, fact.unit)} · {fact.source.replace(/_/g, " ")}</span>
  </li>)}</ul>;
}

function FactMetric({ fact, title, compact = false }: { fact: Fact; title: string; compact?: boolean }) {
  return <div className={compact ? "fact-metric fact-metric-compact" : "fact-metric"}>
    <span className="fact-metric-title">{title}</span>
    <strong className="fact-metric-value">{formatRaw(fact.value, fact.unit)}</strong>
    <span className="fact-provenance">{factProvenance(fact)}</span>
  </div>;
}

function factProvenance(fact: Fact): string {
  if (fact.basis === "user_provided" && fact.source === "user_input") return "Source: Planner-provided";
  if (fact.basis === "verified_evidence") return "Source: Verified evidence";
  if (fact.basis === "unverified_evidence") return "Source: Evidence requiring verification";
  if (fact.basis === "assumption") return fact.source === "user_input" ? "Source: Planner assumption" : `Source: ${sourceCaption(fact.source)} · Assumption`;
  if (fact.basis === "simulated") return "Source: Prepared data";
  if (fact.basis === "derived") {
    if (fact.source === "trace_workflow") return "Source: TRACE assessment";
    if (fact.source === "user_input") return "Source: Derived from planner input";
    if (fact.source === "simulated") return "Source: Derived from prepared data";
    return `Source: ${sourceCaption(fact.source)} · Derived`;
  }
  if (fact.basis === "unknown") return "Source: Not available";
  return `Source: ${sourceCaption(fact.source)}`;
}

function sourceCaption(source: Source): string {
  switch (source) {
    case "user_input": return "Planner input";
    case "simulated": return "Prepared data";
    case "sap_hana_cloud": return "SAP HANA Cloud";
    case "sap_genai_hub": return "SAP Generative AI Hub";
    case "trace_workflow": return "TRACE assessment";
  }
}

type CandidateRecord = Record<string, unknown>;

function CandidateOptions({ value }: { value: unknown }) {
  let raw = typeof value === "string" ? value : JSON.stringify(value, null, 2) ?? String(value);
  let parsed = value;
  let malformed = false;
  if (typeof value === "string") {
    try { parsed = JSON.parse(value); } catch { malformed = true; }
  }
  const candidates = Array.isArray(parsed)
    ? parsed.filter((candidate): candidate is CandidateRecord => isRecord(candidate))
    : [];
  const validArray = Array.isArray(parsed);

  return (
    <div className="candidate-options">
      {candidates.length ? <div className="candidate-record-list">
        {candidates.map((candidate, index) => <CandidateOption key={`${String(candidate.option_id ?? "option")}-${index}`} candidate={candidate} index={index} />)}
      </div> : <p className="candidate-data-note">{value === null || value === undefined ? "No candidate options provided." : malformed || !validArray ? "Candidate options are not available as a readable list." : "No candidate records found."}</p>}
      <details className="candidate-raw-json">
        <summary>View raw JSON</summary>
        <pre>{raw}</pre>
      </details>
    </div>
  );
}

function CandidateOption({ candidate, index }: { candidate: CandidateRecord; index: number }) {
  const id = displayValue(candidate.option_id) ?? `Recovery option ${index + 1}`;
  const compliance = asRecord(candidate.compliance);
  const carrier = compliance ? asRecord(compliance.carrier) : null;
  const supplier = compliance ? asRecord(compliance.supplier) : null;
  const tcu = compliance ? asRecord(compliance.tcu) : null;
  return (
    <details className="candidate-record">
      <summary><strong>{id}</strong><span>{displayValue(candidate.option_type) ?? "Option type not provided"}</span>
        {candidate.arrival_day !== undefined ? <span>Arrival {candidate.arrival_day === null ? "not provided" : `Day ${String(candidate.arrival_day)}`}</span> : null}</summary>
      <div className="candidate-detail-grid">
        <CandidateField label="Option type" value={candidate.option_type} />
        <CandidateField label="Arrival day" value={candidate.arrival_day} format="day" />
        <CandidateField label="Quantity" value={candidate.quantity} />
        <CandidateField label="Cost" value={candidate.cost} />
        {compliance ? <>
          <CandidateField label="Carrier" value={carrier?.carrier_id} />
          <CandidateField label="Carrier qualified" value={carrier?.qualified} />
          <CandidateField label="Supplier" value={supplier?.supplier_id} />
          <CandidateField label="Supplier qualified" value={supplier?.qualified} />
          <CandidateField label="Source site" value={asRecord(compliance.source_site)?.site_id} />
          <CandidateField label="Source GDP authorized" value={asRecord(compliance.source_site)?.gdp_authorized} />
          <CandidateField label="Receiving site" value={asRecord(compliance.receiving_site)?.site_id} />
          <CandidateField label="Receiving GDP authorized" value={asRecord(compliance.receiving_site)?.gdp_authorized} />
          <CandidateField label="TCU" value={tcu?.tcu_id} />
          <CandidateField label="Product temperature range" value={temperatureRange(tcu, "product_min_c", "product_max_c")} />
          <CandidateField label="Ambient temperature range" value={temperatureRange(tcu, "ambient_min_c", "ambient_max_c")} />
          <CandidateField label="Expected ambient range" value={temperatureRange(compliance, "expected_ambient_min_c", "expected_ambient_max_c")} />
          <CandidateField label="Validated duration" value={tcu?.validated_duration_hours} suffix="hours" />
          <CandidateField label="Declared TCU usage" value={compliance.declared_tcu_usage_hours} suffix="hours" />
          <CandidateField label="Temperature monitoring" value={tcu?.monitoring} />
          <CandidateField label="Released" value={compliance.released} />
          <CandidateField label="Batch traceable" value={compliance.batch_traceable} />
          <CandidateField label="Excursions" value={compliance.excursions} />
        </> : null}
      </div>
    </details>
  );
}

function CandidateField({ label: fieldLabel, value, format, suffix }: {
  label: string; value: unknown; format?: "day"; suffix?: string;
}) {
  return <div className="candidate-field"><span>{fieldLabel}</span><strong>{renderCandidateValue(value, format, suffix)}</strong></div>;
}

function renderCandidateValue(value: unknown, format?: "day", suffix?: string): string {
  if (value === null || value === undefined) return "Not provided";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.length ? JSON.stringify(value) : "None";
  if (isRecord(value)) return JSON.stringify(value);
  if (typeof value === "string" && value.toLowerCase() === "unknown") return "Not available";
  if (format === "day" && (typeof value === "number" || typeof value === "string")) return `Day ${String(value)}`;
  return `${String(value)}${suffix ? ` ${suffix}` : ""}`;
}

function temperatureRange(record: CandidateRecord | null, minKey: string, maxKey: string): string | undefined {
  if (!record || record[minKey] === undefined || record[maxKey] === undefined || record[minKey] === null || record[maxKey] === null) return undefined;
  return `${String(record[minKey])} to ${String(record[maxKey])} °C`;
}

function displayValue(value: unknown): string | null {
  return value === null || value === undefined || value === "" ? null : String(value);
}

function asRecord(value: unknown): CandidateRecord | null {
  return isRecord(value) ? value : null;
}

function isRecord(value: unknown): value is CandidateRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function TypeQuestion({ question, onAnswer }: { question: Question; onAnswer: (type: string) => void }) {
  return (
    <article className="question guided-question">
      <p className="guided-question-prompt">{question.prompt}</p>
      <div className="row">{(question.options ?? []).map((option) => (
        <button key={option} className="secondary" type="button" onClick={() => onAnswer(option)}>{label(option)}</button>
      ))}</div>
    </article>
  );
}

function AnswerForm({ question, onAnswer }: { question: Question; onAnswer: (answer: Record<string, unknown>) => void }) {
  const [form, setForm] = useState(question.accepted_answer_forms[0] ?? "value");
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState("");
  const [rationale, setRationale] = useState("");

  function submit() {
    const parsed = (() => { try { return JSON.parse(value); } catch { return value; } })();
    onAnswer({ question_id: question.question_id, form, value: form === "unknown" ? null : parsed,
               unit: unit || null, rationale: form === "assumption" ? rationale : null });
  }

  return (
    <article className="question guided-question">
      <p className="guided-question-prompt">{question.prompt} <span className="muted small">{question.reason}</span></p>
      <div className="guided-answer-row">
        <label>Answer format
          <select value={form} onChange={(e) => setForm(e.target.value)}>
          {question.accepted_answer_forms.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        </label>
        {form !== "unknown" ? <label>Answer value
          <input placeholder="Value (JSON for groups)" value={value} onChange={(e) => setValue(e.target.value)} />
        </label> : null}
        {form !== "unknown" ? <label>Unit
          <input placeholder="For example, day or inventory_units" value={unit} onChange={(e) => setUnit(e.target.value)} />
        </label> : null}
        {form === "assumption" ? <label className="rationale-control">Rationale
          <input placeholder="Required when using an assumption" value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </label> : null}
        <button type="button" onClick={submit}>Answer</button>
      </div>
    </article>
  );
}
