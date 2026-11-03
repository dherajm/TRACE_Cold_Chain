import type { ComparisonView, Impact, TracedValue } from "../api/types";
import { formatRaw, formatValue } from "../lib/format";
import { comparisonIsIdentical, changedInputCount } from "../lib/workspaceComparison";

type InventoryMetric = "stockout" | "breach" | "unmet" | "minimum" | "prevents" | "safety" | "extraStockout" | "extraSafety";

const INVENTORY_METRICS: { key: InventoryMetric; label: string }[] = [
  { key: "stockout", label: "Stock-out day" },
  { key: "breach", label: "Safety-stock breach day" },
  { key: "unmet", label: "Total unmet demand" },
  { key: "minimum", label: "Minimum end-of-day inventory" },
  { key: "prevents", label: "Prevents stock-out" },
  { key: "safety", label: "Maintains safety stock" },
  { key: "extraStockout", label: "Extra units to avoid stock-out" },
  { key: "extraSafety", label: "Extra units to maintain safety stock" },
];

function orderedIds(view: ComparisonView, names: Record<string, string>): string[] {
  const baselineId = view.variant_ids.find((id) => names[id] === "Baseline");
  return baselineId ? [baselineId, ...view.variant_ids.filter((id) => id !== baselineId)] : view.variant_ids;
}

function metricValue(impact: Impact | undefined, key: InventoryMetric): string {
  if (!impact) return "—";
  if ("status" in impact) return `Not available · ${impact.reason}`;
  const value: TracedValue | boolean = (() => {
    switch (key) {
      case "stockout": return impact.stockout_day;
      case "breach": return impact.breach_day;
      case "unmet": return impact.total_unmet_demand;
      case "minimum": return impact.min_end_of_day_inventory;
      case "prevents": return impact.prevents_stockout;
      case "safety": return impact.maintains_safety_stock;
      case "extraStockout": return impact.extra_to_avoid_stockout.quantity;
      case "extraSafety": return impact.extra_to_maintain_safety_stock.quantity;
    }
  })();
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return formatValue(value);
}

function recommendationExplanation(view: ComparisonView, variantId: string): string {
  const recommendation = view.recommendation[variantId];
  if (!recommendation) return "No ranked candidate passed compliance, so TRACE made no recommendation.";
  const selected = view.candidates.find((row) => row.candidate_id === recommendation)?.by_variant[variantId];
  const rank = selected?.rank;
  const higherIneligible = view.candidates
    .map((row) => ({ candidateId: row.candidate_id, candidate: row.by_variant[variantId] }))
    .filter(({ candidate }) => candidate?.rank !== null && candidate?.rank !== undefined && rank !== null && rank !== undefined
      && candidate.rank < rank && candidate.compliant === false)
    .sort((left, right) => (left.candidate?.rank ?? Infinity) - (right.candidate?.rank ?? Infinity))[0];
  const selectedRank = rank === null || rank === undefined ? "unranked" : `rank ${rank}`;
  const base = `${recommendation} is the highest-ranked compliant option (${selectedRank}).`;
  if (!higherIneligible?.candidate) return base;
  const failures = (higherIneligible.candidate.compliance_findings ?? [])
    .filter((finding) => !finding.passed)
    .map((finding) => `${finding.rule_id}: ${finding.reason.replace(/^(not_met|insufficient_data):\s*/, "")}`);
  const reason = failures.length ? failures.join("; ") : "it is not compliance-eligible";
  return `${higherIneligible.candidateId} ranks ${higherIneligible.candidate.rank} but is not eligible (${reason}). ${base}`;
}

export function WorkspaceComparison({ view, names, units = {} }: {
  view: ComparisonView; names: Record<string, string>; units?: Record<string, string | null>;
}) {
  const ids = orderedIds(view, names);
  const changedCount = changedInputCount(view);
  const identical = comparisonIsIdentical(view);
  const changedArrival = (candidateId: string) => {
    const values = ids.map((id) => view.candidates.find((row) => row.candidate_id === candidateId)?.by_variant[id]?.arrival_day);
    return new Set(values.map((value) => JSON.stringify(value))).size > 1;
  };

  return (
    <div className="workspace-comparison">
      <section aria-labelledby="comparison-inputs-heading">
        <div className="comparison-section-heading">
          <div><p className="eyebrow">ASSUMPTIONS</p><h3 id="comparison-inputs-heading">Changed inputs</h3></div>
          <span className={`comparison-count ${changedCount ? "has-changes" : "no-changes"}`}>
            {changedCount} changed {changedCount === 1 ? "input" : "inputs"}
          </span>
        </div>
        {changedCount === 0 ? (
          <p className={`comparison-identical ${identical ? "is-identical" : "outputs-differ"}`} role="status">
            {identical
              ? "These variants currently have identical inputs and matching results."
              : "These variants have the same inputs; output differences are shown below."}
          </p>
        ) : (
          <div className="comparison-table-wrap">
            <table className="comparison-input-table">
              <thead><tr><th>Changed assumption</th>{ids.map((id) => <th key={id}>{names[id] ?? id}</th>)}</tr></thead>
              <tbody>{view.input_differences.map((difference) => (
                <tr className="comparison-changed-row" key={difference.input_name}>
                  <th scope="row"><code>{difference.input_name}</code><span>Changed</span></th>
                  {ids.map((id) => (
                    <td key={id} className="comparison-changed-value">
                      {formatRaw(difference.values_by_variant[id], units[difference.input_name])}
                    </td>
                  ))}
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="comparison-inventory-heading">
        <div className="comparison-section-heading">
          <div><p className="eyebrow">SERVICE EXPOSURE</p><h3 id="comparison-inventory-heading">Inventory impact</h3></div>
        </div>
        <div className="comparison-table-wrap">
          <table className="comparison-metric-table">
            <thead><tr><th>Metric</th>{ids.map((id) => <th key={id}>{names[id] ?? id}</th>)}</tr></thead>
            <tbody>{INVENTORY_METRICS.map(({ key, label }) => {
              const values = Object.fromEntries(ids.map((id) => [id, metricValue(view.inventory_metrics[id], key)]));
              const changed = new Set(Object.values(values)).size > 1;
              return <tr className={changed ? "comparison-changed-row" : ""} key={key}>
                <th scope="row">{label}{changed ? <span>Changed</span> : null}</th>
                {ids.map((id) => <td key={id} className={changed ? "comparison-changed-value" : ""}>{values[id]}</td>)}
              </tr>;
            })}</tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="comparison-candidates-heading">
        <div className="comparison-section-heading">
          <div><p className="eyebrow">RECOVERY OPTIONS</p><h3 id="comparison-candidates-heading">Candidate performance and eligibility</h3></div>
        </div>
        <p className="comparison-rule-explanation">
          Performance rank orders operational outcomes. Rank does not establish compliance. TRACE recommends the highest-ranked compliant option.
        </p>
        <div className="comparison-table-wrap">
          <table className="comparison-candidate-table">
            <thead><tr><th>Candidate</th>{ids.map((id) => <th key={id}>{names[id] ?? id}</th>)}</tr></thead>
            <tbody>{view.candidates.map((row) => (
              <tr key={row.candidate_id}>
                <th scope="row">{row.candidate_id}</th>
                {ids.map((id) => {
                  const candidate = row.by_variant[id];
                  if (!candidate) return <td key={id}>—</td>;
                  const findings = candidate.compliance_findings ?? [];
                  const passed = findings.filter((finding) => finding.passed).length;
                  return <td key={id}>
                    <div className="comparison-candidate-cell">
                      <span className="comparison-rank">Performance rank <strong>{candidate.rank ?? "—"}</strong></span>
                      <span className={changedArrival(row.candidate_id) ? "comparison-arrival changed" : "comparison-arrival"}>
                        Arrival <strong>{formatRaw(candidate.arrival_day, "day")}</strong>
                      </span>
                      <span className="comparison-candidate-metric">Transit {formatRaw(candidate.transit_hours, "hours")} · Cost {formatRaw(candidate.cost)}</span>
                      <span className={`comparison-eligibility ${candidate.compliant === true ? "eligible" : candidate.compliant === false ? "ineligible" : "unknown"}`}>
                        Compliance {candidate.compliant === true ? "Eligible" : candidate.compliant === false ? "Not eligible" : "Not evaluated"}
                      </span>
                      {findings.length > 0 ? (
                        <details className="comparison-compliance-details">
                          <summary>Compliance findings · {passed}/{findings.length} passed</summary>
                          <ul>{findings.map((finding) => (
                            <li className={finding.passed ? "rule-passed" : "rule-failed"} key={finding.rule_id}>
                              <strong>{finding.rule_id}</strong><span>{finding.reason.replace(/^(met|not_met|insufficient_data):\s*/, "")}</span>
                            </li>
                          ))}</ul>
                        </details>
                      ) : null}
                    </div>
                  </td>;
                })}
              </tr>
            ))}</tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="comparison-recommendation-heading" className="comparison-recommendation-section">
        <div className="comparison-section-heading">
          <div><p className="eyebrow">DECISION</p><h3 id="comparison-recommendation-heading">Final recommendation</h3></div>
        </div>
        <div className="comparison-recommendation-grid">
          {ids.map((id) => {
            const recommendation = view.recommendation[id];
            return <article key={id} className="comparison-recommendation-card">
              <span>{names[id] ?? id}</span>
              <strong>{recommendation ?? "No eligible recommendation"}</strong>
              <p>{recommendationExplanation(view, id)}</p>
            </article>;
          })}
        </div>
      </section>

      <section aria-labelledby="comparison-dossier-heading" className="comparison-dossier-section">
        <h3 id="comparison-dossier-heading">Dossier versions</h3>
        <div className="comparison-dossier-values">
          {ids.map((id) => <span key={id}><strong>{names[id] ?? id}</strong><code>{view.dossier_version[id]?.slice(0, 12) ?? "—"}</code></span>)}
        </div>
      </section>
    </div>
  );
}
