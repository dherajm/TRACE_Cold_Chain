// Workspace views (Phase 5 batches 3 to 5): inventory risk (batch 3), recovery options (batch 4), compliance
// results (batch 5). They render the server's run; nothing here estimates, ranks, or checks compliance.

import type { CandidateEvaluation, ComplianceResult, Fact, Impact, InventoryImpact, Run, TracedValue } from "../api/types";
import { formatValue } from "../lib/format";
import { BasisLabel, Card, Value } from "./common";

type Why = (traceId: string) => void;

/** FR-WS-09: highlight what changed since the variant's previous run; a first run has no previous one. */
export function changedFor(run: Run, ...prefixes: string[]): boolean {
  return run.sequence > 1 && run.changed_outputs.some((pointer) => prefixes.some((prefix) => pointer.startsWith(prefix)));
}

function known(impact: Impact): impact is InventoryImpact {
  return !("status" in impact);
}

// --- Inventory runway and evidence-backed risk drivers ------------------------------------------------------------

export function InventoryRisk({ run, facts, onWhy }: { run: Run; facts: Fact[]; onWhy: Why }) {
  const out = run.outputs.analyzer_output;
  const impact = out.baseline_impact;
  const fact = (name: string) => facts.find((item) => item.name === name);
  return (
    <Card title="Supply continuity">
      <div className={changedFor(run, "/analyzer_output/baseline") ? "changed" : ""}>
        <p className="risk-summary">How long this location can operate before inventory becomes critical, based on the current recovery assessment.</p>
        <div className="inventory-inputs">
          <InventoryInput label="Available inventory" fact={fact("opening_inventory")} />
          <InventoryInput label="Daily demand" fact={fact("daily_demand")} />
          <InventoryInput label="Safety stock" fact={fact("safety_stock")} />
          <div className="inventory-input"><span>Expected shipment arrival</span><strong><Value value={out.baseline_arrival} onWhy={onWhy} /></strong></div>
          {known(impact) ? <div className="inventory-input"><span>Days of cover</span><strong><Value value={impact.days_of_cover} onWhy={onWhy} duration /></strong></div> : null}
        </div>
        {known(impact) ? (
          <>
            <InventoryRunway impact={impact} arrival={out.baseline_arrival} onWhy={onWhy} />
            <RiskDrivers run={run} impact={impact} />
          </>
        ) : (
          <>
            <p className="warning">A supply-continuity projection is not available: {impact.reason}</p>
            <RiskDrivers run={run} impact={impact} />
          </>
        )}
      </div>
    </Card>
  );
}

function InventoryInput({ label, fact }: { label: string; fact: Fact | undefined }) {
  return <div className="inventory-input">
    <span>{label}</span>
    <strong>{fact ? formatValue({
      value: fact.value, unit: fact.unit, basis: fact.basis, source: fact.source, null_meaning: null,
      supporting_inputs: [], trace_id: null, unknown_reason: null,
    }) : "Not available"}</strong>
    {fact ? <small><BasisLabel basis={fact.basis} /></small> : null}
  </div>;
}

function InventoryRunway({ impact, arrival, onWhy }: { impact: InventoryImpact; arrival: TracedValue<number>; onWhy: Why }) {
  if (impact.horizon.empty || impact.projection.length === 0) {
    return <p className="runway-empty">The projection horizon is empty. The model records the current-plan arrival on Day 1.</p>;
  }
  const eventDays = [arrival.value, impact.breach_day.value, impact.stockout_day.value]
    .filter((day): day is number => typeof day === "number");
  const lastDay = Math.max(1, ...impact.projection.map((row) => row.day), ...eventDays);
  const position = (day: number) => (lastDay === 1 ? 0 : ((day - 1) / (lastDay - 1)) * 100);
  const events: { key: string; title: string; value: TracedValue<number>; className: string }[] = [
    ...(arrival.value === null ? [] : [{ key: "arrival", title: "Expected shipment arrival", value: arrival, className: "arrival" }]),
    ...(impact.breach_day.value === null ? [] : [{ key: "breach", title: "Safety-stock breach", value: impact.breach_day, className: "breach" }]),
    ...(impact.stockout_day.value === null ? [] : [{ key: "stockout", title: "Projected stockout", value: impact.stockout_day, className: "stockout" }]),
  ];

  return <div className="inventory-runway">
    <div className="runway-heading"><strong>Inventory coverage timeline</strong><span>Based on the current persisted run</span></div>
    <div className="runway-track-wrap">
      <div className="runway-track" role="img" aria-label={`Projected inventory coverage from Day 1 through Day ${lastDay}`}>
        {events.map((event) => <span key={event.key} className={`runway-marker ${event.className}`}
          style={{ left: `${position(event.value.value as number)}%` }} />)}
      </div>
      <div className="runway-axis"><span>Day 1</span><span>Day {lastDay}</span></div>
    </div>
    {events.length ? <ul className="runway-events">
      {events.map((event) => <li key={event.key} className={`runway-event ${event.className}`}>
        <span className="runway-event-mark" aria-hidden="true" />
        <span><strong>{event.title}</strong><Value value={event.value} onWhy={onWhy} /></span>
      </li>)}
    </ul> : <p className="runway-no-events">No safety-stock breach or stockout is projected within the calculated horizon; expected arrival is {formatValue(arrival)}.</p>}
  </div>;
}

function RiskDrivers({ run, impact }: { run: Run; impact: Impact }) {
  const risks: { key: string; title: string; level: string; reason: string; matters: string; source: string }[] = [];
  if (known(impact)) {
    if (impact.stockout_day.value !== null) risks.push({
      key: "stockout", title: "Inventory stockout exposure", level: "Critical",
      reason: `Stockout is projected on ${formatValue(impact.stockout_day)}.`,
      matters: "The current plan may leave demand unmet before inbound supply arrives.",
      source: `Stock-out Clock · ${impact.stockout_day.source.replace(/_/g, " ")}`,
    });
    else if (impact.total_unmet_demand.value !== null && impact.total_unmet_demand.value > 0) risks.push({
      key: "unmet-demand", title: "Unmet demand exposure", level: "High",
      reason: `${formatValue(impact.total_unmet_demand)} of demand is projected to be unmet.`,
      matters: "The current plan does not cover all modeled demand before arrival.",
      source: `Stock-out Clock · ${impact.total_unmet_demand.source.replace(/_/g, " ")}`,
    });
    if (impact.breach_day.value !== null) risks.push({
      key: "safety-stock", title: "Safety-stock exposure", level: "Elevated",
      reason: `Safety stock is projected to be breached on ${formatValue(impact.breach_day)}.`,
      matters: "Inventory falls below the supplied reserve threshold before expected arrival.",
      source: `Stock-out Clock · ${impact.breach_day.source.replace(/_/g, " ")}`,
    });
  } else {
    risks.push({
      key: "inventory-coverage", title: "Inventory exposure cannot be assessed", level: "Review",
      reason: impact.reason, matters: "The available inputs do not support an inventory continuity projection.",
      source: `Baseline impact · ${impact.source.replace(/_/g, " ")}`,
    });
  }

  for (const result of Object.values(run.outputs.compliance_results)) {
    for (const rule of Object.values(result.rule_results)) {
      if (rule.passed) continue;
      const needsVerification = rule.reason.startsWith("insufficient_data");
      risks.push({
        key: `${result.candidate_id}-${rule.rule_id}`, title: `Cold-chain compliance · ${result.candidate_id}`,
        level: needsVerification ? "Review" : "High",
        reason: `${rule.rule_id}: ${rule.reason}`,
        matters: needsVerification ? "This rule could not be confirmed from the available inputs." : "This candidate is not eligible under the recorded compliance assessment.",
        source: `${result.rule_pack_id} ${result.rule_pack_version} · ${result.source.replace(/_/g, " ")}`,
      });
    }
  }

  return <section className="risk-drivers" aria-labelledby="risk-drivers-title">
    <div className="risk-drivers-heading"><div><p className="eyebrow">ASSESSMENT FINDINGS</p><h3 id="risk-drivers-title">Risk drivers</h3></div>
      <span>{risks.length} {risks.length === 1 ? "finding" : "findings"}</span></div>
    {risks.length ? <ul className="risk-driver-list">{risks.map((risk) => <li key={risk.key}>
      <div className="risk-driver-title"><strong>{risk.title}</strong><span className={`risk-level risk-level-${risk.level.toLowerCase()}`}>{risk.level}</span></div>
      <p>{risk.reason}</p><p className="risk-driver-matters">{risk.matters}</p><small>Source: {risk.source}</small>
    </li>)}</ul> : <p className="muted small">No inventory or compliance findings were returned for this run.</p>}
  </section>;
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
            <span className="eyebrow">RECOMMENDED ELIGIBLE OPTION</span>
            <strong>{recommendedOption.candidate_id}</strong>
            <span className="recommendation-rank">Performance rank {recommendedOption.rank ?? "—"}</span>
          </div>
          <div className="recommendation-reasoning">
            <span className="reasoning-label">Recommendation basis</span>
            <p className="muted small">Performance rank compares operational outcomes. Compliance eligibility is assessed separately.</p>
            <div className="reasoning-metrics">
              <span>Arrival <strong><Value value={recommendedOption.arrival_day} onWhy={onWhy} /></strong></span>
              <span>Unmet demand <strong><Value value={recommendedOption.resulting_total_unmet_demand} onWhy={onWhy} /></strong></span>
              <span>Eligibility <strong>{recommendedCompliance ? <span className={recommendedCompliance.compliant ? "compliance-pill compliant" : "compliance-pill noncompliant"}>
                {recommendedCompliance.compliant ? "Eligible" : "Not eligible"}</span> : <span className="muted">Not evaluated</span>}</strong></span>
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
            <tr><th>Performance rank</th><th>Candidate</th><th>Route status</th><th>Transit duration</th><th>Expected arrival</th><th>Unmet demand</th>
              <th>Projected stockout</th><th>Cost</th><th>Eligibility</th></tr>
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
                    {c.candidate_id === recommended ? <span className="badge">recommended eligible option</span> : null}</td>
                  <td>{estimate ? estimate.status : c.candidate_kind === "supply_option" ? "supply option" : ""}
                    {c.not_ranked_reason ? <div className="muted small">{c.not_ranked_reason}</div> : null}</td>
                  <td>{estimate ? <Value value={estimate.total_transit_hours} onWhy={onWhy} /> : "—"}</td>
                  <td><Value value={c.arrival_day} onWhy={onWhy} /></td>
                  <td><Value value={c.resulting_total_unmet_demand} onWhy={onWhy} /></td>
                  <td>{formatValue(c.resulting_stockout_day)}</td>
                  <td><Value value={c.cost} onWhy={onWhy} /></td>
                  <td>{compliance ? <span className={compliance.compliant ? "compliance-pill compliant" : "compliance-pill noncompliant"}>
                    {compliance.compliant ? "Eligible" : "Not eligible"}</span> : <span className="muted">Not evaluated</span>}</td>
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
