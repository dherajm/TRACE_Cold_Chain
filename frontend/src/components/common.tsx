// Shared interface pieces (Technical Design §10.1 components/common; FR-UI-07, FR-UI-14, FR-UI-15, FR-TRC-05).

import type { ReactNode } from "react";

import { ApiError } from "../api/client";
import type { Basis, TraceEntry, TracedValue } from "../api/types";
import { BASIS_TEXT, formatRaw, formatValue } from "../lib/format";

export function BasisLabel({ basis }: { basis: Basis }) {
  return <span className={`basis basis-${basis}`}>{BASIS_TEXT[basis]}</span>;
}

export function SimulatedBadge({ show }: { show: boolean }) {
  return show ? <span className="badge badge-simulated" title="Some displayed data is simulated">SIMULATED DATA</span> : null;
}

export function ErrorBanner({ error }: { error: unknown }) {
  if (!error) return null;
  const known = error instanceof ApiError;
  return (
    <div className="error" role="alert">
      <strong>{known ? error.code : "ERROR"}</strong>: {known ? error.message : "something went wrong"}
      {known && error.field ? <span className="muted"> (field: {error.field})</span> : null}
    </div>
  );
}

export function Loading({ what }: { what: string }) {
  return <div className="loading">Recalculating {what}…</div>;
}

export function Disclaimer() {
  return (
    <p className="disclaimer">
      Demo authentication, not production security. Estimates come from a simulated network unless marked
      user-provided or evidence-based. The GDP rules are an illustrative demo rule pack, not validated regulatory logic.
    </p>
  );
}

/** A value with its basis label and a "Why?" link to its trace entry when it has one (FR-TRC-05). */
export function Value({ value, onWhy, duration }: {
  value: TracedValue | null | undefined; onWhy?: (traceId: string) => void; duration?: boolean;
}) {
  if (!value) return <span className="muted">—</span>;
  return (
    <span className="value">
      <span>{formatValue(value, { duration })}</span> <BasisLabel basis={value.basis} />
      {value.trace_id && onWhy ? (
        <button className="link" onClick={() => onWhy(value.trace_id as string)} type="button">Why?</button>
      ) : null}
      {value.unknown_reason ? <span className="muted small"> {value.unknown_reason}</span> : null}
    </span>
  );
}

/** The trace of one output: its rule, version, inputs with bases, and intermediate values (FR-TRC-01, FR-TRC-05). */
export function WhyPanel({ entry, onClose }: { entry: TraceEntry | null; onClose: () => void }) {
  if (!entry) return null;
  return (
    <aside className="why">
      <header>
        <strong>Why: {entry.output_ref}</strong>
        <button onClick={onClose} type="button">Close</button>
      </header>
      <p>Rule <code>{entry.rule_id}</code> version <code>{entry.rule_version}</code>, source {entry.source}</p>
      <table>
        <thead><tr><th>Input</th><th>Value</th><th>Basis</th></tr></thead>
        <tbody>
          {entry.inputs.map((input, i) => (
            <tr key={i}>
              <td className="clip"><code>{input.ref.kind === "run_output" ? `output ${input.ref.path}`
                : `${input.ref.kind} ${input.ref.id}${input.ref.path ?? ""}`}</code></td>
              <td className="clip">{Array.isArray(input.value) ? `${input.value.length} items` : formatRaw(input.value)}</td>
              <td><BasisLabel basis={input.basis} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      {Object.keys(entry.intermediate_values).length ? (
        <details><summary>Intermediate values</summary><pre>{JSON.stringify(entry.intermediate_values, null, 2)}</pre></details>
      ) : null}
    </aside>
  );
}

export function Card({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card">
      <header className="card-head"><h2>{title}</h2>{actions}</header>
      {children}
    </section>
  );
}
