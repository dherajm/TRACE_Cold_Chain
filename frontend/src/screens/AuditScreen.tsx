// The audit trail (Phase 5 batch 7; FR-AUD-01, FR-UI-13): every entry of the decision, in order, read-only.

import { useEffect, useState } from "react";

import type { AuditEntry } from "../api/types";
import { Card, ErrorBanner } from "../components/common";
import { useSession } from "../session/SessionContext";

export function AuditScreen({ decisionId }: { decisionId: string }) {
  const { api } = useSession();
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => { api.audit(decisionId).then(setEntries).catch(setError); }, [api, decisionId]);

  return (
    <div className="audit-screen">
      <header className="dossier-heading audit-heading">
        <div><p className="eyebrow">DECISION RECORD · HISTORY</p><h1>Audit history</h1>
          <p className="muted">Append-only event history for decision <code>{decisionId}</code>. Entries cannot be changed or deleted.</p></div>
      </header>
      <Card title="Recorded events">
      <ErrorBanner error={error} />
      <div className="audit-table-wrap">
      <table className="audit-table">
        <thead><tr><th>#</th><th>Time</th><th>Decision</th><th>Actor</th><th>Action</th><th>State</th><th>Variant</th><th>Run</th><th>Dossier version</th><th>Source</th><th>Summary</th></tr></thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.audit_id}>
              <td><span className="audit-sequence">{e.audit_id}</span></td>
              <td className="small audit-time">{e.timestamp.replace("T", " ").slice(0, 19)}</td>
              <td className="small"><code>{e.decision_id ?? "—"}</code></td>
              <td>{e.actor}</td>
              <td><code className="audit-action">{e.action}</code></td>
              <td className="small">{e.previous_state || e.new_state ? <span className="audit-transition">{e.previous_state ?? "—"} <span aria-hidden="true">→</span> {e.new_state ?? "—"}</span> : ""}</td>
              <td className="small"><code>{e.variant_id ?? "—"}</code></td>
              <td className="small"><code>{e.run_id ?? "—"}</code></td>
              <td className="small"><code>{e.dossier_version ?? "—"}</code></td>
              <td className="small">{e.source}</td>
              <td className="small clip">{[e.input_summary, e.output_summary].filter(Boolean).join(" · ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </Card>
    </div>
  );
}
