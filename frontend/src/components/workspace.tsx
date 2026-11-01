// Workspace views (Phase 5 batches 3 to 5): inventory risk (batch 3), recovery options (batch 4), compliance
// results (batch 5). They render the server's run; nothing here estimates, ranks, or checks compliance.

import type { CandidateEvaluation, ComplianceResult, Impact, InventoryImpact, Run } from "../api/types";
import { formatValue } from "../lib/format";
import { Card, Value } from "./common";

type Why = (traceId: string) => void;

/** FR-WS-09: highlight what changed since the variant's previous run; a first run has no previous one. */
export function changedFor(run: Run, ...prefixes: string[]): boolean {
  return run.sequence > 1 && run.changed_outputs.some((pointer) => prefixes.some((prefix) => pointer.startsWith(prefix)));
}

function known(impact: Impact): impact is InventoryImpact {
  return !("status" in impact);
}

// --- Batch 3: inventory risk ---------------------------------------------------------------------------------------

export function InventoryChart({ impact, safetyStock }: { impact: InventoryImpact; safetyStock: number | null }) {
  const rows = impact.projection;
  if (!rows.length) return <p className="muted">Empty horizon: the shipment arrives on Day 1.</p>;
  const width = 640, height = 220, pad = 36;
  const top = Math.max(...rows.map((r) => r.end_of_day_inventory + r.demand_met), safetyStock ?? 0, 1);
  const x = (i: number) => pad + (i * (width - 2 * pad)) / Math.max(rows.length - 1, 1);
  const y = (v: number) => height - pad - (v * (height - 2 * pad)) / top;
  const breachIndex = impact.breach_day.value === null ? -1 : rows.findIndex((row) => row.day === impact.breach_day.value);
  const stockoutIndex = impact.stockout_day.value === null ? -1 : rows.findIndex((row) => row.day === impact.stockout_day.value);
  const labelBox = (index: number, text: string) => {
    const boxWidth = Math.min(width - 2 * pad, text.length * 5.7 + 12);
    const left = Math.max(pad, Math.min(width - pad - boxWidth, x(index) - boxWidth / 2));
    return { left, width: boxWidth };
  };
  const path = rows.map((r, i) => `${i ? "L" : "M"}${x(i)},${y(r.end_of_day_inventory)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="chart" role="img" aria-label="Projected end-of-day inventory">
      <line x1={pad} y1={height - pad} x2={width - pad} y2={height - pad} className="axis" />
      <line x1={pad} y1={pad} x2={pad} y2={height - pad} className="axis" />
      {safetyStock !== null ? (
        <>
          <line x1={pad} x2={width - pad} y1={y(safetyStock)} y2={y(safetyStock)} className="safety" />
          <text x={width - pad} y={y(safetyStock) - 4} textAnchor="end" className="small">safety stock</text>
        </>
      ) : null}
      <path d={path} className="inventory" />
      {breachIndex >= 0 ? (
        <g className="chart-marker chart-marker-breach">
          <line x1={x(breachIndex)} x2={x(breachIndex)} y1={pad + 4} y2={height - pad} />
          <circle cx={x(breachIndex)} cy={y(rows[breachIndex].end_of_day_inventory)} r={5} />
          {(() => {
            const text = `Safety-stock breach · Day ${rows[breachIndex].day}`;
            const box = labelBox(breachIndex, text);
            return <g className="chart-event-label">
              <rect x={box.left} y={pad + 2} width={box.width} height={17} rx={4} />
              <text x={box.left + 6} y={pad + 14}>{text}</text>
            </g>;
          })()}
        </g>
      ) : null}
      {stockoutIndex >= 0 ? (
        <g className="chart-marker chart-marker-stockout">
          <line x1={x(stockoutIndex)} x2={x(stockoutIndex)} y1={pad + 4} y2={height - pad} />
          <circle cx={x(stockoutIndex)} cy={y(rows[stockoutIndex].end_of_day_inventory)} r={5} />
          {(() => {
            const text = `Stock-out · Day ${rows[stockoutIndex].day}`;
            const box = labelBox(stockoutIndex, text);
            return <g className="chart-event-label">
              <rect x={box.left} y={pad + 22} width={box.width} height={17} rx={4} />
              <text x={box.left + 6} y={pad + 34}>{text}</text>
            </g>;
          })()}
        </g>
      ) : null}
      {rows.map((r, i) => (
        <g key={r.day}>
          <circle cx={x(i)} cy={y(r.end_of_day_inventory)} r={3} className={r.unmet_demand > 0 ? "unmet" : "dot"}>
            <title>Day {r.day}: end {r.end_of_day_inventory}, unmet {r.unmet_demand}</title>
          </circle>
          {rows.length <= 40 || i % 5 === 0 ? <text x={x(i)} y={height - pad + 14} textAnchor="middle" className="small">{r.day}</text> : null}
        </g>
      ))}
      <text x={pad} y={pad - 8} className="small">units</text>
    </svg>
  );
}

export function InventoryRisk({ run, safetyStock, onWhy }: { run: Run; safetyStock: number | null; onWhy: Why }) {
  const out = run.outputs.analyzer_output;
  const impact = out.baseline_impact;
  return (
    <Card title="Disruption impact & inventory risk">
      <div className={changedFor(run, "/analyzer_output/baseline") ? "changed" : ""}>
        <p className="risk-summary">Current plan <span className="summary-separator">·</span> expected arrival <strong><Value value={out.baseline_arrival} onWhy={onWhy} /></strong></p>
        {known(impact) ? (
          <>
            <div className="metric-strip">
              <div className="metric-tile metric-neutral"><span>Days of cover</span><strong><Value value={impact.days_of_cover} onWhy={onWhy} duration /></strong></div>
              <div className={impact.stockout_day.value !== null ? "metric-tile metric-risk" : impact.stockout_day.null_meaning === "does_not_occur" ? "metric-tile metric-good" : "metric-tile metric-neutral"}>
                <span>Stock-out</span><strong><Value value={impact.stockout_day} onWhy={onWhy} /></strong>
              </div>
              <div className={impact.total_unmet_demand.value !== null ? impact.total_unmet_demand.value > 0 ? "metric-tile metric-risk" : "metric-tile metric-good" : "metric-tile metric-neutral"}>
                <span>Unmet demand</span><strong><Value value={impact.total_unmet_demand} onWhy={onWhy} /></strong>
              </div>
            </div>
            <InventoryChart impact={impact} safetyStock={safetyStock} />
            <dl className="metrics">
              <dt>Days of cover</dt><dd><Value value={impact.days_of_cover} onWhy={onWhy} duration /></dd>
              <dt>Safety-stock breach</dt><dd><Value value={impact.breach_day} onWhy={onWhy} /></dd>
              <dt>Stock-out</dt><dd><Value value={impact.stockout_day} onWhy={onWhy} /></dd>
              <dt>Unmet before arrival</dt><dd><Value value={impact.total_unmet_demand} onWhy={onWhy} /></dd>
              <dt>Extra to avoid stock-out</dt>
              <dd><Value value={impact.extra_to_avoid_stockout.quantity} onWhy={onWhy} /> by {formatValue(impact.extra_to_avoid_stockout.needed_by_day)}</dd>
              <dt>Extra to keep safety stock</dt>
              <dd><Value value={impact.extra_to_maintain_safety_stock.quantity} onWhy={onWhy} /> by {formatValue(impact.extra_to_maintain_safety_stock.needed_by_day)}</dd>
            </dl>
          </>
        ) : (
          <p className="warning">Baseline impact: Unknown ({impact.reason})</p>
        )}
      </div>
    </Card>
  );
}

// --- Batch 4: recovery options ------------------------------------------------------------------------------------

export function RecoveryOptions({ run, onWhy }: { run: Run; onWhy: Why }) {
  const out = run.outputs.analyzer_output;
  const candidates = Object.values(out.recovery.candidates).sort(
    (a, b) => (a.rank ?? 1e9) - (b.rank ?? 1e9) || a.candidate_id.localeCompare(b.candidate_id));
  const alternatives = out.transport_estimates?.alternatives ?? {};
  const recommended = run.outputs.recommended_candidate_id;
  const recommendedOption = candidates.find((candidate) => candidate.candidate_id === recommended);
  const recommendedCompliance = recommended ? run.outputs.compliance_results[recommended] : undefined;
  const unavailableGroups = Object.values(out.transport_estimates?.unavailable_modes ?? {}).reduce((groups, mode) => {
    const reason = mode.reason.replace(/^Not available:\s*/i, "").trim();
    const key = reason.toLowerCase();
    const group = groups.find((item) => item.key === key);
    if (group) group.modes.push(mode.mode_class);
    else groups.push({ key, reason, modes: [mode.mode_class] });
    return groups;
  }, [] as { key: string; reason: string; modes: string[] }[]);
  const sectionReason = out.transport_section_note?.replace(/^Not available:\s*/i, "").trim().toLowerCase();
  const sectionModes = sectionReason ? unavailableGroups.filter((group) => group.key === sectionReason) : [];
  const distinctUnavailable = unavailableGroups.filter((group) => !sectionModes.includes(group));
  return (
    <Card title="Recovery options">
      {recommendedOption ? (
        <div className="recommendation-callout">
          <div className="recommendation-heading">
            <span className="eyebrow">RECOMMENDED RESPONSE</span>
            <strong>{recommendedOption.candidate_id}</strong>
            <span className="recommendation-rank">Rank {recommendedOption.rank ?? "—"}</span>
          </div>
          <div className="recommendation-reasoning">
            <span className="reasoning-label">Decision basis</span>
            <div className="reasoning-metrics">
              <span>Arrival <strong><Value value={recommendedOption.arrival_day} onWhy={onWhy} /></strong></span>
              <span>Unmet demand <strong><Value value={recommendedOption.resulting_total_unmet_demand} onWhy={onWhy} /></strong></span>
              <span>Compliance <strong>{recommendedCompliance ? <span className={recommendedCompliance.compliant ? "compliance-pill compliant" : "compliance-pill noncompliant"}>
                {recommendedCompliance.compliant ? "Compliant" : "Not compliant"}</span> : <span className="muted">—</span>}</strong></span>
              <span>Cost <strong><Value value={recommendedOption.cost} onWhy={onWhy} /></strong></span>
            </div>
          </div>
        </div>
      ) : null}
      {out.transport_section_note ? <p className="availability-note">{out.transport_section_note}
        {sectionModes.length ? <span> · Affected modes: {sectionModes.flatMap((group) => group.modes).join(", ")}</span> : null}
      </p> : null}
      {out.recovery.cost_comparability?.note ? <p className="warning">{out.recovery.cost_comparability.note}</p> : null}
      {candidates.length === 0 ? <p className="warning">No candidates were provided, so there is no recommendation.</p> : (
        <table>
          <thead>
            <tr><th>Rank</th><th>Candidate</th><th>Status</th><th>Transit</th><th>Arrival</th><th>Unmet</th>
              <th>Stock-out</th><th>Cost</th><th>Compliance</th></tr>
          </thead>
          <tbody>
            {candidates.map((c: CandidateEvaluation) => {
              const estimate = alternatives[c.candidate_id];
              const compliance = run.outputs.compliance_results[c.candidate_id];
              const changed = changedFor(run, `/analyzer_output/recovery/candidates/${c.candidate_id}/`,
                                         `/analyzer_output/transport_estimates/alternatives/${c.candidate_id}/`);
              return (
                <tr key={c.candidate_id} className={[changed ? "changed" : "", c.candidate_id === recommended ? "recommended" : ""].join(" ")}>
                  <td>{c.rank ?? "—"}</td>
                  <td><strong>{c.candidate_id}</strong>{c.is_current_plan ? <span className="muted small"> current plan</span> : null}
                    {c.candidate_id === recommended ? <span className="badge">recommended</span> : null}</td>
                  <td>{estimate ? estimate.status : c.candidate_kind === "supply_option" ? "supply option" : ""}
                    {c.not_ranked_reason ? <div className="muted small">{c.not_ranked_reason}</div> : null}</td>
                  <td>{estimate ? <Value value={estimate.total_transit_hours} onWhy={onWhy} /> : "—"}</td>
                  <td><Value value={c.arrival_day} onWhy={onWhy} /></td>
                  <td><Value value={c.resulting_total_unmet_demand} onWhy={onWhy} /></td>
                  <td>{formatValue(c.resulting_stockout_day)}</td>
                  <td><Value value={c.cost} onWhy={onWhy} /></td>
                  <td>{compliance ? <span className={compliance.compliant ? "compliance-pill compliant" : "compliance-pill noncompliant"}>
                    {compliance.compliant ? "Compliant" : "Not compliant"}</span> : <span className="muted">—</span>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {distinctUnavailable.map((group) => (
        <p key={group.key} className="availability-note">{group.modes.join(", ")}: {group.reason}</p>
      ))}
    </Card>
  );
}

// --- Batch 5: compliance results ----------------------------------------------------------------------------------

export function ComplianceResults({ run }: { run: Run }) {
  const results = Object.values(run.outputs.compliance_results).sort((a, b) => a.candidate_id.localeCompare(b.candidate_id));
  if (!results.length) return <Card title="Compliance results"><p className="muted">No candidates to check.</p></Card>;
  const rules = Object.keys(results[0].rule_results);
  const pack: ComplianceResult = results[0];
  return (
    <Card title="Compliance results">
      <p className="muted small">Rule pack {pack.rule_pack_id} {pack.rule_pack_version} (thresholds {pack.rule_set_version}).
        An illustrative demo rule pack, not validated regulatory logic.</p>
      <table className="matrix">
        <thead><tr><th>Candidate</th>{rules.map((r) => <th key={r}>{r.replace("GDP-", "")}</th>)}<th>Result</th></tr></thead>
        <tbody>
          {results.map((result) => (
            <tr key={result.candidate_id}>
              <td><strong>{result.candidate_id}</strong></td>
              {rules.map((r) => {
                const rule = result.rule_results[r];
                const text = rule.passed ? "pass" : rule.reason.startsWith("insufficient_data") ? "data?" : "fail";
                return <td key={r} className={rule.passed ? "pass" : "fail"} title={rule.reason}>{text}</td>;
              })}
              <td><span className={result.compliant ? "compliance-pill compliant" : "compliance-pill noncompliant"}>
                {result.compliant ? "Compliant" : "Not compliant"}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
