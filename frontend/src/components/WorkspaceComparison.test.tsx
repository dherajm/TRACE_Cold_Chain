import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { ComparisonView, InventoryImpact, RuleResult, TracedValue } from "../api/types";
import { WorkspaceComparison } from "./WorkspaceComparison";
import { changedInputCount, comparisonIsIdentical, variantInputDescription } from "../lib/workspaceComparison";

const ruleIds = [
  "GDP-TEMP-01", "GDP-TEMP-02", "GDP-TEMP-03", "GDP-TEMP-04", "GDP-PARTNER-01",
  "GDP-PARTNER-02", "GDP-TRANSIT-01", "GDP-STATUS-01", "GDP-TRACE-01",
];

function traced(value: number | null, unit: string | null = null): TracedValue<number> {
  return {
    value, null_meaning: value === null ? "does_not_occur" : null, unit, basis: "user_provided", source: "user_input",
    supporting_inputs: [], trace_id: null, unknown_reason: null,
  };
}

function inventory(stockout: number | null, unmet: number, minimum: number): InventoryImpact {
  return {
    horizon: { first_day: 1, last_day: 12, empty: false }, projection: [], days_of_cover: traced(10),
    breach_day: traced(null, "day"), stockout_day: traced(stockout, "day"), last_fully_covered_day: traced(12, "day"),
    uncovered_days: traced(unmet ? 1 : 0, "day"), total_unmet_demand: traced(unmet, "inventory_units"),
    min_end_of_day_inventory: traced(minimum, "inventory_units"),
    extra_to_avoid_stockout: { quantity: traced(unmet, "inventory_units"), needed_by_day: traced(stockout, "day") },
    extra_to_maintain_safety_stock: { quantity: traced(unmet, "inventory_units"), needed_by_day: traced(stockout, "day") },
    prevents_stockout: stockout === null, maintains_safety_stock: true, source: "user_input",
  };
}

function findings(candidateId: string): RuleResult[] {
  return ruleIds.map((rule_id) => {
    const fails = candidateId === "OPT-B" && rule_id === "GDP-PARTNER-01";
    return {
      rule_id,
      passed: !fails,
      reason: fails ? "not_met: supplier SUPPLIER-X is not qualified" : "met: requirement satisfied",
    };
  });
}

function comparison(modified = false): ComparisonView {
  const baseline = "baseline";
  const variant = "variant-1";
  const optA = findings("OPT-A");
  const optB = findings("OPT-B");
  return {
    variant_ids: [baseline, variant],
    input_differences: modified ? [
      { input_name: "new_arrival_day", values_by_variant: { [baseline]: 12, [variant]: 15 } },
      { input_name: "daily_demand", values_by_variant: { [baseline]: 420, [variant]: 450 } },
    ] : [],
    candidates: [
      { candidate_id: "OPT-A", by_variant: {
        [baseline]: { arrival_day: 8, transit_hours: 24, cost: null, compliant: true, rank: 2, status: "evaluated", compliance_findings: optA },
        [variant]: { arrival_day: 8, transit_hours: 24, cost: null, compliant: true, rank: 2, status: "evaluated", compliance_findings: optA },
      } },
      { candidate_id: "OPT-B", by_variant: {
        [baseline]: { arrival_day: 7, transit_hours: 20, cost: null, compliant: false, rank: 1, status: "evaluated", compliance_findings: optB },
        [variant]: { arrival_day: modified ? 9 : 7, transit_hours: 20, cost: null, compliant: false, rank: 1, status: "evaluated", compliance_findings: optB },
      } },
    ],
    inventory_metrics: {
      [baseline]: inventory(null, 0, 840),
      [variant]: inventory(modified ? 10 : null, modified ? 420 : 0, modified ? 420 : 840),
    },
    recommendation: { [baseline]: "OPT-A", [variant]: "OPT-A" },
    dossier_version: { [baseline]: "a".repeat(64), [variant]: modified ? "b".repeat(64) : "a".repeat(64) },
  };
}

const names = { baseline: "Baseline", "variant-1": "Variant 1" };

describe("workspace variant comparison", () => {
  it("labels an identical clone from effective input differences, not override presence", () => {
    const view = comparison();
    expect(changedInputCount(view)).toBe(0);
    expect(variantInputDescription(false, view)).toBe("Same as Baseline · no changes yet");
    expect(variantInputDescription(false, null)).toBe("Baseline comparison unavailable");
    expect(comparisonIsIdentical(view)).toBe(true);
    const html = renderToStaticMarkup(<WorkspaceComparison view={view} names={names} />);
    expect(html).toContain("These variants currently have identical inputs and matching results.");
  });

  it("shows the exact number and side-by-side values of changed inputs", () => {
    const view = comparison(true);
    expect(changedInputCount(view)).toBe(2);
    expect(variantInputDescription(false, view)).toBe("2 inputs changed");
    const html = renderToStaticMarkup(<WorkspaceComparison view={view} names={names} units={{ new_arrival_day: "day" }} />);
    expect(html).toContain("2 changed inputs");
    expect(html).toContain("Baseline");
    expect(html).toContain("Variant 1");
    expect(html).toContain("new_arrival_day");
    expect(html).toContain("Day 12");
    expect(html).toContain("Day 15");
    expect(html).toContain("daily_demand");
    expect(html).toContain("comparison-arrival changed");
    expect(html).toContain("Day 9");
    expect(html).toContain("Stock-out day");
    expect(html).toContain("Day 10");
    expect(html).toContain("420 units");
  });

  it("separates rank from compliance and explains the highest-ranked compliant recommendation", () => {
    const html = renderToStaticMarkup(<WorkspaceComparison view={comparison()} names={names} />);
    expect(html).toContain("Performance rank orders operational outcomes.");
    expect(html).toContain("Compliance Not eligible");
    expect(html).toContain("Compliance findings · 8/9 passed");
    expect(html).toContain("GDP-PARTNER-01");
    expect(html).toContain("supplier SUPPLIER-X is not qualified");
    expect(html).toContain("OPT-B ranks 1 but is not eligible");
    expect(html).toContain("OPT-A is the highest-ranked compliant option (rank 2).");
  });
});
