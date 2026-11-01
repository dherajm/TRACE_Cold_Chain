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
    <Card title={`Audit trail: ${decisionId}`}>
      <ErrorBanner error={error} />
      <p className="muted small">Append-only. Entries cannot be changed or deleted.</p>
      <table>
        <thead><tr><th>#</th><th>Time</th><th>Actor</th><th>Action</th><th>State</th><th>Run</th><th>Source</th><th>Summary</th></tr></thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.audit_id}>
              <td>{e.audit_id}</td>
              <td className="small">{e.timestamp.replace("T", " ").slice(0, 19)}</td>
              <td>{e.actor}</td>
              <td><code>{e.action}</code></td>
              <td className="small">{e.previous_state || e.new_state ? `${e.previous_state ?? "—"} → ${e.new_state ?? "—"}` : ""}</td>
              <td className="small">{e.run_id ? e.run_id.slice(0, 8) : ""}</td>
              <td className="small">{e.source}</td>
              <td className="small clip">{[e.input_summary, e.output_summary].filter(Boolean).join(" · ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
