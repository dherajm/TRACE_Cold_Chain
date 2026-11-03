// Read-only activity view of the decision's persisted audit entries.

import { useEffect, useState } from "react";

import type { AuditEntry } from "../api/types";
import { ErrorBanner } from "../components/common";
import { useSession } from "../session/SessionContext";

const ACTION_LABELS: Record<string, string> = {
  "scenario.submitted": "Scenario received",
  "clarification.answered": "Planner information submitted",
  "routing.decided": "Scenario routing recorded",
  "state.transitioned": "Decision state updated",
  "state.transition_refused": "State change refused",
  "workspace.created": "Assessment workspace created",
  "run.created": "Recovery assessment completed",
  "run.rejected": "Recovery assessment could not be completed",
  "dossier.versioned": "Decision dossier updated",
  "approval.granted": "Approval recorded",
  "approval.refused": "Approval request refused",
  "rejection.recorded": "Decision rejected",
  "execution.simulated": "Sandbox execution recorded",
  "scenario.withdrawn": "Scenario withdrawn",
  "evidence.added": "Evidence recorded",
  "evidence.verified": "Evidence verification recorded",
  "decision_variant.changed": "Decision option changed",
};

export function AuditScreen({ decisionId }: { decisionId: string }) {
  const { api } = useSession();
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    setError(null);
    api.audit(decisionId).then(setEntries).catch(setError).finally(() => setLoading(false));
  }, [api, decisionId]);

  return (
    <div className="audit-screen">
      <header className="dossier-heading audit-heading">
        <div><p className="eyebrow">DECISION RECORD · PERSISTED ACTIVITY</p><h1>Audit trail</h1>
          <p className="muted">Recorded application actions for decision <code>{decisionId}</code>, in timestamp order.</p></div>
      </header>
      <section className="card audit-activity-card">
        <header className="card-head"><h2>Recorded activity</h2>
          <span className="audit-count">{loading ? "Loading" : `${entries.length} ${entries.length === 1 ? "event" : "events"}`}</span>
        </header>
        <ErrorBanner error={error} />
        {loading ? <p className="muted">Loading recorded activity…</p>
          : entries.length === 0 && !error ? <div className="audit-empty-state">
            <strong>No recorded activity</strong><p>This decision has no persisted audit events.</p>
          </div> : null}
        {entries.length ? <ol className="audit-timeline">
          {entries.map((entry) => <AuditEvent key={entry.audit_id} entry={entry} />)}
        </ol> : null}
      </section>
    </div>
  );
}

export function AuditEvent({ entry }: { entry: AuditEntry }) {
  const transition = entry.previous_state || entry.new_state
    ? `${entry.previous_state ? stateLabel(entry.previous_state) : "Start"} → ${entry.new_state ? stateLabel(entry.new_state) : "—"}`
    : null;
  const metadata = [
    ["Decision", entry.decision_id], ["Variant", entry.variant_id], ["Run", entry.run_id],
    ["Dossier version", entry.dossier_version], ["Analyzer", entry.analyzer_id],
    ["Analyzer version", entry.analyzer_version], ["Rule set", entry.rule_set_version],
    ["Model", entry.model_name],
  ].filter((row): row is [string, string] => typeof row[1] === "string" && row[1].length > 0);

  return <li className="audit-event">
    <span className="audit-event-marker" aria-hidden="true" />
    <article className="audit-event-card">
      <header className="audit-event-header">
        <div><h3>{ACTION_LABELS[entry.action] ?? entry.action.replace(/[._]/g, " ")}</h3>
          <p>By <strong>{actorLabel(entry.actor)}</strong> <span aria-hidden="true">·</span> <time dateTime={entry.timestamp}>{utcTimestamp(entry.timestamp)}</time></p>
          <p className="audit-related-decision">Decision <code>{entry.decision_id}</code></p>
        </div>
        <span className="audit-event-id">Event #{entry.audit_id}</span>
      </header>
      {transition ? <p className="audit-transition">{transition}</p> : null}
      {entry.output_summary ? <p className="audit-outcome"><strong>Outcome</strong>{entry.output_summary}</p> : null}
      {entry.input_summary ? <p className="audit-input"><strong>Recorded input</strong>{entry.input_summary}</p> : null}
      <details className="audit-event-details">
        <summary>Event details</summary>
        <dl>
          <dt>Action type</dt><dd><code>{entry.action}</code></dd>
          <dt>Source</dt><dd>{entry.source.replace(/_/g, " ")}</dd>
          {metadata.map(([label, value]) => <div className="audit-detail-row" key={label}>
            <dt>{label}</dt><dd><code>{value}</code></dd>
          </div>)}
        </dl>
      </details>
    </article>
  </li>;
}

function actorLabel(actor: string): string {
  if (actor === "orchestrator") return "TRACE orchestrator";
  if (actor === "router") return "Scenario router";
  return actor;
}

function stateLabel(state: string): string {
  if (state === "EXECUTED_SIMULATED") return "Sandbox execution";
  return state.toLowerCase().replace(/_/g, " ").replace(/\b\w/g, (character) => character.toUpperCase());
}

function utcTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return `${new Intl.DateTimeFormat("en-GB", {
    day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
    hourCycle: "h23", timeZone: "UTC",
  }).format(date)} UTC`;
}
