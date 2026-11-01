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

  useEffect(() => {
    fetch("/examples/index.json").then((r) => r.json()).then(setExamples).catch(() => setExamples([]));
    api.analyzers().then(setAnalyzers).catch(setError);
  }, [api]);

  async function loadExample(file: string) {
    const body = await (await fetch(`/examples/${file}`)).json();
    body.scenario_id = `${body.scenario_id}-${Date.now().toString(36)}`;  // a fresh decision for each demo run
    setText(JSON.stringify(body, null, 2));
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
    <div className="grid two">
      <Card title="New disruption scenario" actions={
        <span className="row">{examples.map((e) => (
          <button key={e.file} onClick={() => loadExample(e.file)} type="button" className="secondary">{e.title}</button>
        ))}</span>}>
        <textarea className="json" value={text} onChange={(e) => setText(e.target.value)} rows={28} spellCheck={false} />
        <div className="row">
          <button onClick={submit} disabled={busy} type="button">{busy ? "Submitting…" : "Submit scenario"}</button>
          <span className="muted">or open an existing one:</span>
          <input placeholder="scenario ID" value={openId} onChange={(e) => setOpenId(e.target.value)} />
          <button className="secondary" disabled={!openId} onClick={() => onSubmitted(openId)} type="button">Open</button>
        </div>
        <ErrorBanner error={error} />
      </Card>
      <Card title="Inputs the analyzer reads">
        <table>
          <thead><tr><th>Input</th><th>Type</th><th>Unit</th><th>Required</th></tr></thead>
          <tbody>
            {schema.map((field) => (
              <tr key={field.name}>
                <td><code>{field.name}</code></td>
                <td>{field.type}</td>
                <td>{field.unit ?? ""}</td>
                <td>{field.required ? "yes" : field.required_group ? field.required_group.split("/")[1].replace("_", " ") : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
