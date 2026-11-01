// Scenario intake (FR-UI-02, FR-UI-03; spec §10.1): load a sample scenario or write one. The structured facts
// are edited as JSON, checked by the server; the analyzer's input schema is listed beside it (from GET /analyzers).

import { useEffect, useState } from "react";

import type { AnalyzerRegistration } from "../api/types";
import { Card, ErrorBanner } from "../components/common";
import { useSession } from "../session/SessionContext";

interface Example {
  file: string;
  title: string;
}

const EMPTY = { scenario_id: "", declared_type: "transport_disruption", description: "", structured_facts: {} };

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

  const schema = analyzers[0]?.input_schema ?? [];
  return (
    <div className="intake-page">
      <header className="intake-heading">
        <p className="eyebrow">TRACE · COLD-CHAIN DECISION SUPPORT</p>
        <h1>Start with a disruption scenario</h1>
        <p className="muted">Choose a prepared example to explore the workflow, or open an existing scenario. Advanced configuration remains available below.</p>
      </header>

      <section className="sample-section" aria-labelledby="sample-heading">
        <div className="intake-section-heading"><div><p className="eyebrow">QUICK START</p><h2 id="sample-heading">Choose a sample scenario</h2></div>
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
          {!examples.length ? <p className="muted">Sample scenarios are unavailable. You can still use Advanced configuration.</p> : null}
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
        <summary><span><strong>Advanced configuration</strong><small>Edit scenario JSON or inspect the analyzer input schema.</small></span></summary>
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
          : <p className="muted small">Choose a sample above, or configure a scenario in Advanced configuration.</p>}
        <button onClick={submit} disabled={busy || loadingExample !== null} type="button">
          {busy ? "Submitting scenario…" : selectedExample ? "Start selected scenario" : "Submit configured scenario"}
        </button>
        {busy ? <span className="loading" role="status">Creating the decision record…</span> : null}
        <ErrorBanner error={error} />
      </section>
    </div>
  );
}
