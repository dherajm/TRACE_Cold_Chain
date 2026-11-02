import type { ComparisonView, Impact } from "../api/types";

export function changedInputCount(view: ComparisonView): number {
  return view.input_differences.length;
}

export function variantInputDescription(isBaseline: boolean, comparison?: ComparisonView | null): string {
  if (isBaseline) return "Original inputs · immutable reference";
  if (comparison === undefined) return "Checking inputs against Baseline…";
  if (comparison === null) return "Baseline comparison unavailable";
  const count = changedInputCount(comparison);
  if (count === 0) return "Same as Baseline · no changes yet";
  return `${count} input${count === 1 ? "" : "s"} changed`;
}

function impactValues(impact: Impact | undefined): unknown {
  if (!impact) return null;
  if ("status" in impact) return [impact.status, impact.reason];
  return [
    impact.horizon.first_day,
    impact.horizon.last_day,
    impact.horizon.empty,
    impact.projection.map(({ day, receipts, demand, demand_met, unmet_demand, end_of_day_inventory }) =>
      [day, receipts, demand, demand_met, unmet_demand, end_of_day_inventory]),
    impact.days_of_cover.value,
    impact.breach_day.value,
    impact.stockout_day.value,
    impact.last_fully_covered_day.value,
    impact.uncovered_days.value,
    impact.total_unmet_demand.value,
    impact.min_end_of_day_inventory.value,
    impact.extra_to_avoid_stockout.quantity.value,
    impact.extra_to_avoid_stockout.needed_by_day.value,
    impact.extra_to_maintain_safety_stock.quantity.value,
    impact.extra_to_maintain_safety_stock.needed_by_day.value,
    impact.prevents_stockout,
    impact.maintains_safety_stock,
  ];
}

function candidateValues(view: ComparisonView, candidateId: string, variantId: string): unknown {
  const candidate = view.candidates.find((row) => row.candidate_id === candidateId)?.by_variant[variantId];
  if (!candidate) return null;
  return [candidate.arrival_day, candidate.transit_hours, candidate.cost, candidate.compliant, candidate.rank,
    candidate.status, (candidate.compliance_findings ?? []).map(({ rule_id, passed, reason }) => [rule_id, passed, reason])];
}

function sameValues(values: unknown[]): boolean {
  if (values.length < 2) return false;
  const first = JSON.stringify(values[0]);
  return values.every((value) => JSON.stringify(value) === first);
}

/** Compare the user-visible results, excluding run IDs and trace provenance. */
export function comparisonIsIdentical(view: ComparisonView): boolean {
  const ids = view.variant_ids;
  if (ids.length < 2 || view.input_differences.length > 0) return false;

  const sameCandidates = view.candidates.every((row) => sameValues(ids.map((id) => candidateValues(view, row.candidate_id, id))));
  const sameInventory = sameValues(ids.map((id) => impactValues(view.inventory_metrics[id])));
  const sameRecommendations = sameValues(ids.map((id) => view.recommendation[id] ?? null));
  const sameDossiers = sameValues(ids.map((id) => view.dossier_version[id] ?? null));
  return sameCandidates && sameInventory && sameRecommendations && sameDossiers;
}
