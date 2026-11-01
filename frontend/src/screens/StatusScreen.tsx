// Disruption monitoring (Phase 5 batch 2; FR-UI-04 to FR-UI-06): the decision's state, the scenario facts with
// their bases, missing inputs, clarification questions, the coverage outcome, evidence, and withdrawal.

import { useCallback, useEffect, useState } from "react";

import type { EvidenceRecord, Question, ScenarioView } from "../api/types";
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

  return (
    <div className="stack">
      <Card title={`Scenario ${scenarioId}`} actions={routed ? <button onClick={onWorkspace} type="button">Open workspace</button> : null}>
        <ol className="states">
          {PIPELINE.map((s) => <li key={s} className={s === state ? "current" : ""}>{label(s.toLowerCase())}</li>)}
          {!PIPELINE.includes(state) ? <li className="current">{label(state.toLowerCase())}</li> : null}
        </ol>
        <p>Type: <strong>{view.scenario_type ?? "not set"}</strong> {view.scenario_subtype ? `(${view.scenario_subtype})` : ""}
          <span className="muted"> — {view.type_status}</span></p>
        {state === "COVERAGE_UNAVAILABLE" ? (
          <p className="warning">No registered analyzer covers this scenario. TRACE cannot assess it; withdraw it or change the input.</p>
        ) : null}
        <ErrorBanner error={error} />
      </Card>

      {view.missing_inputs.length || view.questions.length ? (
        <Card title="Clarification needed">
          {view.missing_inputs.length ? (
            <p>Missing: {view.missing_inputs.map((m) => <code key={m.input_name}>{m.input_name}</code>)}</p>
          ) : null}
          {typeQuestion ? <TypeQuestion question={typeQuestion} onAnswer={(t) =>
            act(() => api.clarify(scenarioId, { type_confirmation: { scenario_type: t } }))} /> : null}
          {view.questions.filter((q) => q.target !== "type_confirmation").map((q) => (
            <AnswerForm key={q.question_id} question={q} onAnswer={(answer) =>
              act(() => api.clarify(scenarioId, { answers: [answer] }))} />
          ))}
        </Card>
      ) : null}

      <Card title="Facts">
        <table>
          <thead><tr><th>Input</th><th>Value</th><th>Basis</th><th>Source</th><th>Entered by</th></tr></thead>
          <tbody>
            {view.facts.map((f) => (
              <tr key={f.fact_id}>
                <td><code>{f.name}</code></td>
                <td className="clip">{formatRaw(f.value, f.unit)}</td>
                <td><BasisLabel basis={f.basis} /></td>
                <td>{f.source}</td>
                <td>{f.extraction_method}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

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

function TypeQuestion({ question, onAnswer }: { question: Question; onAnswer: (type: string) => void }) {
  return (
    <div className="question">
      <p>{question.prompt}</p>
      <div className="row">{(question.options ?? []).map((option) => (
        <button key={option} className="secondary" type="button" onClick={() => onAnswer(option)}>{label(option)}</button>
      ))}</div>
    </div>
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
    <div className="question">
      <p>{question.prompt} <span className="muted small">{question.reason}</span></p>
      <div className="row">
        <select value={form} onChange={(e) => setForm(e.target.value)}>
          {question.accepted_answer_forms.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        {form !== "unknown" ? <input placeholder="value (JSON for groups)" value={value} onChange={(e) => setValue(e.target.value)} /> : null}
        {form !== "unknown" ? <input placeholder="unit" value={unit} onChange={(e) => setUnit(e.target.value)} /> : null}
        {form === "assumption" ? <input placeholder="rationale (required)" value={rationale} onChange={(e) => setRationale(e.target.value)} /> : null}
        <button type="button" onClick={submit}>Answer</button>
      </div>
    </div>
  );
}
