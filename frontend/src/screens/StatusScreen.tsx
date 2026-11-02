// Disruption monitoring (Phase 5 batch 2; FR-UI-04 to FR-UI-06): the decision's state, the scenario facts with
// their bases, missing inputs, clarification questions, the coverage outcome, evidence, and withdrawal.

import { useCallback, useEffect, useState } from "react";

import type { EvidenceRecord, Fact, Question, ScenarioView } from "../api/types";
import { BasisLabel, Card, ErrorBanner } from "../components/common";
import { formatRaw, label } from "../lib/format";
import { useSession } from "../session/SessionContext";

const PIPELINE = ["RECEIVED", "DETECTED", "ASSESSED", "OPTIONS_GENERATED", "COMPLIANCE_CHECKED", "PENDING_APPROVAL",
                  "APPROVED", "EXECUTED_SIMULATED"];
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
  const [evidence, setEvidence] = useState<EvidenceRecord[]>([]);
  const [evidenceText, setEvidenceText] = useState(JSON.stringify(EVIDENCE_TEMPLATE, null, 2));
  const [reason, setReason] = useState("");

  const load = useCallback(() => api.getScenario(scenarioId).then(setView).catch(setError), [api, scenarioId]);
  useEffect(() => { load(); }, [load]);

  async function act(action: () => Promise<unknown>) {
    setError(null);
    try {
      const result = await action();
      if (result && typeof result === "object" && "decision" in result) setView(result as ScenarioView);
    } catch (caught) {
      setError(caught);
    }
  }

  if (!view) return <><ErrorBanner error={error} /><p className="muted">Loading scenario…</p></>;
  const state = view.decision.state;
  const routed = view.decision.workspace_id !== null;
  const typeQuestion = view.questions.find((q) => q.target === "type_confirmation");
  const scenarioName = view.scenario_subtype ?? view.scenario_type;
  const currentIndex = PIPELINE.indexOf(state);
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
          <p className="scenario-metadata">Scenario ID <code>{scenarioId}</code><span>·</span>{label(view.type_status)}</p>
        </div>
        {routed ? <button className="workspace-primary-action" onClick={onWorkspace} type="button">Open workspace <span aria-hidden="true">→</span></button> : null}
      </header>

      <Card title="Decision lifecycle">
        <ol className="lifecycle-progress" aria-label={`Decision lifecycle, current state ${label(state.toLowerCase())}`}>
          {PIPELINE.map((stage, index) => {
            const status = stage === state ? "current" : currentIndex >= 0 && index < currentIndex ? "complete" : "upcoming";
            return <li key={stage} className={`lifecycle-stage ${status}`}>
              <span className="stage-marker">{status === "complete" ? "✓" : index + 1}</span>
              <span className="stage-name">{label(stage.toLowerCase())}</span>
            </li>;
          })}
          {!PIPELINE.includes(state) ? <li className="lifecycle-stage current special-stage">
            <span className="stage-marker">•</span><span className="stage-name">{label(state.toLowerCase())}</span>
          </li> : null}
        </ol>
        <p className="lifecycle-caption">Current status: <strong>{label(state.toLowerCase())}</strong>
          <span className="muted"> · Scenario type {view.scenario_type ? label(view.scenario_type) : "not set"}</span>
        </p>
        {state === "COVERAGE_UNAVAILABLE" ? (
          <p className="warning">No registered analyzer covers this scenario. TRACE cannot assess it; withdraw it or change the input.</p>
        ) : null}
        <ErrorBanner error={error} />
      </Card>

      <Card title="Shipment at a glance">
        {shipmentFacts.length ? <div className="shipment-glance-grid">
          {shipmentFacts.map(({ fact, title }) => <FactMetric key={fact.fact_id} fact={fact} title={title} />)}
        </div> : <p className="muted">No shipment summary fields are available for this scenario.</p>}
      </Card>

      {assumptionFacts.length ? <Card title="Operational assumptions">
        <div className="assumptions-list">
          {assumptionFacts.map(({ fact, title }) => <FactMetric key={fact.fact_id} fact={fact} title={title} compact />)}
        </div>
      </Card> : null}

      {view.missing_inputs.length || view.questions.length ? (
        <Card title="A few details to complete the picture">
          <p className="clarification-guidance">Answer the follow-up prompts below. TRACE will validate each answer through the existing scenario workflow.</p>
          {view.missing_inputs.length ? (
            <div className="clarification-missing"><span>Still needed</span>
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
        <p className="muted">Evidence is never fetched automatically. Record what you have, then verify it.</p>
        <textarea className="json" rows={10} value={evidenceText} onChange={(e) => setEvidenceText(e.target.value)} />
        <button type="button" onClick={() => act(async () => {
          const record = await api.addEvidence(scenarioId, JSON.parse(evidenceText));
          setEvidence((list) => [...list, record]);
        })}>Add evidence</button>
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

function FactMetric({ fact, title, compact = false }: { fact: Fact; title: string; compact?: boolean }) {
  return <div className={compact ? "fact-metric fact-metric-compact" : "fact-metric"}>
    <span className="fact-metric-title">{title}</span>
    <strong className="fact-metric-value">{formatRaw(fact.value, fact.unit)}</strong>
    <span className="fact-provenance"><BasisLabel basis={fact.basis} /><span>{label(fact.source)}</span></span>
  </div>;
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
  if (typeof value === "string" && value.toLowerCase() === "unknown") return "Unknown";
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
