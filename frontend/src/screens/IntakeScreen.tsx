// Scenario intake (FR-UI-02, FR-UI-03; spec §10.1): load a sample scenario or write one. The structured facts
// are edited as JSON, checked by the server; the analyzer's input schema is listed beside it (from GET /analyzers).

import { useEffect, useState } from "react";

import { ApiError } from "../api/client";
import type { AnalyzerRegistration, ExtractedFactProposal } from "../api/types";
import { Card } from "../components/common";
import { useSession } from "../session/SessionContext";

interface Example {
  file: string;
  title: string;
}

const EMPTY = { scenario_id: "", declared_type: "transport_disruption", description: "", structured_facts: {} };

interface EditableProposal extends ExtractedFactProposal {
  valueText: string;
  confirmed: boolean;
}

export function IntakeScreen({ onSubmitted }: { onSubmitted: (scenarioId: string) => void }) {
  const { api } = useSession();
  const [examples, setExamples] = useState<Example[]>([]);
  const [analyzers, setAnalyzers] = useState<AnalyzerRegistration[]>([]);
  const [text, setText] = useState(JSON.stringify(EMPTY, null, 2));
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [openId, setOpenId] = useState("");
  const [loadingExample, setLoadingExample] = useState<string | null>(null);
  const [selectedExample, setSelectedExample] = useState<Example | null>(null);
  const [selectedDescription, setSelectedDescription] = useState("");
  const [description, setDescription] = useState("");
  const [proposals, setProposals] = useState<EditableProposal[]>([]);
  const [suggestion, setSuggestion] = useState<{ type: string | null; subtype: string | null } | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [extracted, setExtracted] = useState(false);

  useEffect(() => {
    fetch("/examples/index.json").then((r) => r.json()).then(setExamples).catch(() => setExamples([]));
    api.analyzers().then(setAnalyzers).catch(setError);
  }, [api]);

  async function loadExample(file: string) {
    setError(null);
    setLoadingExample(file);
    try {
      const response = await fetch(`/examples/${file}`);
      if (!response.ok) throw new Error("Could not load this sample scenario. Please try again.");
      const body = await response.json();
      body.scenario_id = `${body.scenario_id}-${Date.now().toString(36)}`;  // a fresh decision for each demo run
      setText(JSON.stringify(body, null, 2));
      setSelectedExample(examples.find((example) => example.file === file) ?? null);
      setSelectedDescription(typeof body.description === "string" ? body.description : "");
    } catch (caught) {
      setError(caught);
    } finally {
      setLoadingExample(null);
    }
  }

  async function submit() {
    setError(null);
    let raw: unknown;
    try {
      raw = JSON.parse(text);
    } catch {
      setError(new Error("the scenario is not valid JSON"));
      return;
    }
    setBusy(true);
    try {
      const view = await api.submitScenario(raw);
      onSubmitted(view.decision.decision_id);
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  async function extract() {
    setError(null);
    setExtracting(true);
    setExtracted(false);
    setProposals([]);
    setSuggestion(null);
    try {
      const result = await api.extractIntake(description);
      setProposals(result.facts.map((fact) => ({ ...fact, valueText: JSON.stringify(fact.value), confirmed: false })));
      setSuggestion({ type: result.suggested_type, subtype: result.suggested_subtype });
      setExtracted(true);
    } catch (caught) {
      setError(caught);
    } finally {
      setExtracting(false);
    }
  }

  async function submitConversation() {
    setError(null);
    const structured_facts: Record<string, { value: unknown; unit: string | null }> = {};
    try {
      for (const proposal of proposals.filter((item) => item.confirmed)) {
        structured_facts[proposal.field_name] = { value: JSON.parse(proposal.valueText), unit: proposal.unit };
      }
    } catch {
      setError(new Error("A confirmed fact has invalid JSON. Edit it before continuing."));
      return;
    }
    setBusy(true);
    try {
      const scenarioId = `chat-${crypto.randomUUID().replaceAll("-", "").slice(0, 24)}`;
      const view = await api.submitScenario({ scenario_id: scenarioId, description, structured_facts });
      onSubmitted(view.decision.decision_id);
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  const schema = analyzers[0]?.input_schema ?? [];
  return (
    <div className="intake-page">
      <header className="intake-heading">
        <p className="eyebrow">TRACE · COLD-CHAIN DECISION SUPPORT</p>
        <h1>Disruption Assistant</h1>
        <p className="muted">Describe a disruption in your own words. TRACE will identify relevant details, validate them and guide you through anything missing.</p>
      </header>

      <Card title="Tell us what happened">
        <div className="composer-shell" aria-busy={extracting}>
          <label className="conversation-label" htmlFor="scenario-description">Describe the incident</label>
          <p className="composer-guidance">Include dates, shipment details, inventory or route information when you know them.</p>
          <textarea id="scenario-description" className="conversation-input" rows={6} value={description}
          onChange={(event) => { setDescription(event.target.value); setExtracted(false); setProposals([]); setSuggestion(null); }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
              event.preventDefault();
              if (description.trim() && !extracting && !busy) void extract();
            }
          }}
          aria-describedby="scenario-shortcut"
          placeholder="For example: A biologic shipment was due Day 10 and is now expected Day 15 after a port strike." />
          <div className="composer-footer">
            <span id="scenario-shortcut" className="keyboard-hint">Enter for a new line · ⌘/Ctrl + Enter to analyze</span>
            <button className="analyze-button" type="button" onClick={extract} disabled={!description.trim() || extracting || busy}>
              {extracting ? "Analyzing disruption…" : "Analyze disruption"}
            </button>
          </div>
        </div>
        {extracting ? <p className="intake-progress" role="status">Analyzing the incident with the configured local model…</p> : null}
        <IntakeFeedback error={error} />
        {suggestion?.type ? <div className="suggestion-note"><span className="suggestion-label">TRACE type suggestion</span>
          <strong><code>{suggestion.type}</code>{suggestion.subtype ? <> · <code>{suggestion.subtype}</code></> : null}</strong>
          <span className="muted small">The existing interpreter makes the routing decision.</span>
        </div> : null}
        {extracted ? <div className="proposal-list" aria-live="polite">
          <div className="proposal-list-heading"><div><p className="eyebrow">PLANNER REVIEW</p><h3>Review extracted details</h3></div>
            <span className="muted small">Confirm only details you recognize.</span></div>
          {!proposals.length ? <p className="empty-extraction">No explicit facts were extracted. Continue with the description and answer TRACE’s follow-up questions, or use Manual configuration.</p> : null}
          {proposals.map((proposal, index) => <article className={`proposal-card ${proposal.confirmed ? "proposal-confirmed" : ""}`} key={`${proposal.field_name}-${index}`}>
            <div className="proposal-head"><div><span className="proposal-field-label">PROPOSED FIELD</span><strong><code>{proposal.field_name}</code></strong></div>
              <span className={`proposal-status ${proposal.confirmed ? "is-confirmed" : "is-pending"}`}>{proposal.confirmed ? "Confirmed" : "Needs your review"}</span></div>
            <label>Input field
              <select value={proposal.field_name} onChange={(event) => setProposals((items) => items.map((item, i) => i === index ? { ...item, field_name: event.target.value, confirmed: false } : item))}>
                {analyzers.flatMap((analyzer) => analyzer.input_schema).map((field) => <option key={field.name} value={field.name}>{field.name}</option>)}
              </select>
            </label>
            <label>Proposed value (JSON)
              <input value={proposal.valueText} onChange={(event) => setProposals((items) => items.map((item, i) => i === index ? { ...item, valueText: event.target.value, confirmed: false } : item))} />
            </label>
            <label>Unit
              <input value={proposal.unit ?? ""} onChange={(event) => setProposals((items) => items.map((item, i) => i === index ? { ...item, unit: event.target.value || null, confirmed: false } : item))} placeholder="No unit" />
            </label>
            <div className="proposal-source"><span>SUPPORTING TEXT</span><blockquote>{proposal.source_text}</blockquote></div>
            <div className="proposal-actions">
              <button type="button" className={proposal.confirmed ? "secondary" : ""} onClick={() => setProposals((items) => items.map((item, i) => i === index ? { ...item, confirmed: !item.confirmed } : item))}>
                {proposal.confirmed ? "Undo confirmation" : "Confirm"}
              </button>
              <button type="button" className="secondary" onClick={() => setProposals((items) => items.filter((_, i) => i !== index))}>Reject</button>
            </div>
          </article>)}
          <div className="conversation-actions">
            <button type="button" disabled={busy || !description.trim()} onClick={submitConversation}>
              {busy ? "Submitting scenario…" : proposals.some((proposal) => proposal.confirmed) ? "Continue with confirmed facts" : "Continue with description"}
            </button>
            <span className="muted small">Only facts you confirm are submitted. The backend validates the scenario and asks for anything missing.</span>
          </div>
        </div> : null}
      </Card>

      <section className="sample-section" aria-labelledby="sample-heading">
        <div className="intake-section-heading"><div><p className="eyebrow">QUICK START</p><h2 id="sample-heading">Explore demo scenarios</h2></div>
          <span className="muted small">Each selection creates a fresh scenario ID.</span></div>
        <div className="sample-grid">
          {examples.map((example, index) => (
            <article key={example.file} className={`sample-card ${selectedExample?.file === example.file ? "sample-selected" : ""}`}>
              <span className="sample-number">0{index + 1}</span>
              <h3>{example.title.replace(/\s*\(spec §[^)]+\)/, "")}</h3>
              <p>{selectedExample?.file === example.file && selectedDescription ? selectedDescription : "Prepared demonstration scenario with cold-chain context and decision-support data."}</p>
              <button type="button" className={selectedExample?.file === example.file ? "sample-action selected-action" : "sample-action"}
                      disabled={loadingExample !== null || busy} onClick={() => loadExample(example.file)}>
                {loadingExample === example.file ? "Loading sample…" : selectedExample?.file === example.file ? "Selected · load again" : "Use this scenario"}
              </button>
            </article>
          ))}
          {!examples.length ? <p className="muted">Sample scenarios are unavailable. You can still use Manual configuration.</p> : null}
        </div>
      </section>

      <Card title="Open an existing scenario">
        <div className="existing-scenario-row">
          <label htmlFor="existing-scenario-id">Scenario ID</label>
          <input id="existing-scenario-id" placeholder="Enter an existing scenario ID" value={openId} onChange={(e) => setOpenId(e.target.value)} />
          <button className="secondary" disabled={!openId.trim()} onClick={() => onSubmitted(openId.trim())} type="button">Open scenario</button>
        </div>
      </Card>

      <details className="advanced-config">
        <summary><span><strong>Manual configuration</strong><small>Edit scenario JSON or inspect the analyzer input schema.</small></span></summary>
        <div className="advanced-content">
          <Card title="Scenario JSON" actions={selectedExample ? <span className="selected-sample-tag">Loaded: {selectedExample.title.replace(/\s*\(spec §[^)]+\)/, "")}</span> : null}>
            <p className="muted small">Edit the full structured scenario payload. The server validates it when submitted.</p>
            <textarea className="json" value={text} onChange={(e) => { setText(e.target.value); setSelectedExample(null); setSelectedDescription(""); }} rows={24} spellCheck={false} aria-label="Scenario JSON configuration" />
          </Card>
          <Card title="Analyzer input schema">
            <p className="muted small">Fields recognized by the available analyzer.</p>
            <div className="schema-table-wrap"><table>
              <thead><tr><th>Input</th><th>Type</th><th>Unit</th><th>Required</th></tr></thead>
              <tbody>
                {schema.map((field) => (
                  <tr key={field.name}>
                    <td><code>{field.name}</code></td><td>{field.type}</td><td>{field.unit ?? ""}</td>
                    <td>{field.required ? "yes" : field.required_group ? field.required_group.split("/")[1].replace("_", " ") : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          </Card>
        </div>
      </details>

      <section className="intake-submit">
        {selectedExample ? <p className="selected-feedback"><strong>Ready to start:</strong> {selectedExample.title.replace(/\s*\(spec §[^)]+\)/, "")}</p>
          : <p className="muted small">Choose a sample above, or configure a scenario in Manual configuration.</p>}
        <button onClick={submit} disabled={busy || loadingExample !== null} type="button">
          {busy ? "Submitting scenario…" : selectedExample ? "Start selected scenario" : "Submit configured scenario"}
        </button>
        {busy ? <span className="loading" role="status">Creating the decision record…</span> : null}
        <IntakeFeedback error={error} />
      </section>
    </div>
  );
}

function IntakeFeedback({ error }: { error: unknown }) {
  if (!error) return null;
  const providerError = error instanceof ApiError && error.code.startsWith("LLM_");
  const message = error instanceof Error ? error.message : "Something went wrong. Please try again.";
  const code = error instanceof ApiError ? error.code : null;
  return (
    <div className={`intake-feedback ${providerError ? "provider-feedback" : "validation-feedback"}`} role="alert">
      <span className="feedback-label">{providerError ? "Model service" : "Review needed"}</span>
      {code ? <strong>{code}</strong> : null}
      <p>{message}</p>
      {error instanceof ApiError && error.field ? <span className="muted small">Field: {error.field}</span> : null}
    </div>
  );
}
