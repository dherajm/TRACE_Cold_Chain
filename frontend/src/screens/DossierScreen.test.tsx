import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { DecisionRecord, Dossier, DossierSection, MaterialClaim, TracedValue } from "../api/types";
import { DossierPresentation } from "./DossierScreen";

const version = "a".repeat(64);
const ruleIds = [
  "GDP-TEMP-01", "GDP-TEMP-02", "GDP-TEMP-03", "GDP-TEMP-04", "GDP-PARTNER-01",
  "GDP-PARTNER-02", "GDP-TRANSIT-01", "GDP-STATUS-01", "GDP-TRACE-01",
];

function traced(value: unknown, unit: string | null = null, basis: TracedValue["basis"] = "derived",
  source: TracedValue["source"] = "trace_workflow", unknownReason: string | null = null): TracedValue {
  return {
    value, null_meaning: value === null ? "not_applicable" : null, unit, basis, source,
    supporting_inputs: [], trace_id: "trace-example", unknown_reason: unknownReason,
  };
}

function claim(claimId: string, section: number, text: string, value: TracedValue | null,
  kind = "quantity"): MaterialClaim {
  return {
    claim_id: claimId, section, kind, text, value, basis: value?.basis ?? "unknown",
    source: value?.source ?? "trace_workflow", supporting_inputs: [],
    references: { fact_ids: [], evidence_ids: [], quote_ids: [], trace_ids: [] },
  };
}

function section(number: number, title: string, content: Record<string, unknown> = {}, claims: MaterialClaim[] = [],
  available = true, reason: string | null = null): DossierSection {
  return { number, title, available, not_available_reason: reason, content, claims };
}

function dossier(): Dossier {
  const factClaim = claim("fact-arrival", 1, "original_arrival_day: Day 12", traced(12, "day", "user_provided", "user_input"), "date");
  const impactClaims = [
    claim("impact-arrival", 3, "Current-plan arrival: Day 12", traced(12, "day", "user_provided", "user_input"), "date"),
    claim("impact-cover", 3, "Days of cover: 10 days", traced(10, "day", "derived"), "duration"),
    claim("impact-breach", 3, "Safety-stock breach day: Day 8", traced(8, "day", "derived"), "date"),
    claim("impact-stockout", 3, "Stock-out day: Day 10", traced(10, "day", "simulated", "simulated"), "date"),
    claim("impact-unmet", 3, "Unmet demand before arrival: Unknown", traced(null, "inventory_units", "unknown", "trace_workflow", "inventory impact unavailable"), "quantity"),
    claim("impact-minimum", 3, "Minimum end-of-day inventory: 0 units", traced(0, "inventory_units"), "quantity"),
    claim("impact-extra", 3, "Extra units to avoid a stock-out: 420 units", traced(420, "inventory_units"), "quantity"),
    claim("impact-needed", 3, "Needed by (avoid a stock-out): Day 10", traced(10, "day"), "date"),
    claim("impact-safety-extra", 3, "Extra units to maintain safety stock: 840 units", traced(840, "inventory_units"), "quantity"),
  ];
  const optionClaims = [
    claim("fast-rank", 4, "FAST-1 rank: 1", traced(1), "number"),
    claim("fast-arrival", 4, "FAST-1 arrival day: Day 7", traced(7, "day", "simulated", "simulated"), "date"),
    claim("fast-unmet", 4, "FAST-1 unmet demand before arrival: 200 units", traced(200, "inventory_units"), "quantity"),
    claim("recovery-rank", 4, "REC-2 rank: 2", traced(2), "number"),
    claim("recovery-arrival", 4, "REC-2 arrival day: Day 9", traced(9, "day", "simulated", "simulated"), "date"),
    claim("recovery-quantity", 4, "REC-2 quantity: 280 units", traced(280, "inventory_units", "verified_evidence", "sap_hana_cloud"), "quantity"),
    claim("recovery-cost", 4, "REC-2 cost: Unknown", traced(null, "minor_units", "unknown", "trace_workflow", "no cost estimate"), "cost"),
  ];
  const complianceClaims = ruleIds.flatMap((ruleId) => {
    const failed = ruleId === "GDP-PARTNER-01";
    return [
      claim(`fast-${ruleId}`, 5, `FAST-1 ${failed ? "fails" : "passes"} ${ruleId}: ${failed ? "supplier SUPPLIER-X is not qualified" : "requirement satisfied"}`,
        traced({ passed: !failed, reason: failed ? "supplier SUPPLIER-X is not qualified" : "requirement satisfied" }, null, failed ? "unknown" : "derived"), "compliance_result"),
      claim(`rec-${ruleId}`, 5, `REC-2 passes ${ruleId}: requirement satisfied`,
        traced({ passed: true, reason: "requirement satisfied" }), "compliance_result"),
    ];
  });
  complianceClaims.push(
    claim("fast-compliance", 5, "FAST-1 is not compliant", traced(false), "compliance_result"),
    claim("rec-compliance", 5, "REC-2 is compliant", traced(true), "compliance_result"),
  );

  return {
    sections: [
      section(1, "Scenario summary", { scenario_type: "transport_disruption", scenario_subtype: "port_disruption", facts: [
        { fact_id: "fact-shipment", name: "affected_shipment_id", value: "SHIP-INS-1", unit: null, basis: "user_provided", source: "user_input" },
        { fact_id: "fact-arrival", name: "original_arrival_day", unit: "day", basis: "user_provided", source: "user_input", claim_id: factClaim.claim_id },
      ] }, [factClaim]),
      section(2, "Evidence references", { records: [] }, [], false, "No evidence records are attached."),
      section(3, "Baseline impact", { impact: "known", projection: { output_ref: "baseline_impact/projection", trace_id: "trace-impact" } }, impactClaims),
      section(4, "Options comparison", { transport_note: null, candidates: [
        { candidate_id: "FAST-1", candidate_kind: "transport_alternative", compliance_status: "non_compliant", cost_not_available_reason: "No cost estimate is available" },
        { candidate_id: "REC-2", candidate_kind: "supply_option", compliance_status: "compliant", cost_not_available_reason: null },
      ], cost_note: null, unavailable_modes: [] }, optionClaims),
      section(5, "Compliance results", { statuses: { "FAST-1": "non_compliant", "REC-2": "compliant" } }, complianceClaims),
      section(6, "Recommendation and rationale", {
        recommended_candidate_id: "REC-2",
        rationale: "REC-2 is the highest-ranked compliant candidate (rank 2); FAST-1 ranks first but fails GDP-PARTNER-01 because SUPPLIER-X is not qualified.",
      }, [claim("recommendation", 6, "REC-2 is the highest-ranked compliant candidate", traced(true), "compliance_result")]),
      section(7, "Alternatives", { candidates: [{ candidate_id: "FAST-1", compliant: false, failing_rules: ["GDP-PARTNER-01"] }] }),
      section(8, "Assumptions, uncertainties, and limitations", { unknown_inputs: ["cost"] }),
      section(9, "Required human approval", { required_role: "approver", approvable_candidate_ids: ["REC-2"], required_acknowledgements: ["Review the compliance findings"], dossier_version: version }),
      section(10, "Audit history", { entries: [{ audit_id: 71, action: "approval.granted" }] }),
    ],
    dossier_version: version,
    recommended_candidate_id: "REC-2",
    approvable_candidate_ids: ["REC-2"],
    required_role: "approver",
    simulated_notice: true,
    run_id: "run-1",
    variant_id: "variant-1",
    generated_at: "2026-11-02T00:00:00Z",
  };
}

function decision(state: DecisionRecord["state"]): DecisionRecord {
  const recorded = state === "APPROVED" || state === "EXECUTED_SIMULATED";
  return {
    decision_id: "scn-shipment-1", state, analyzer: { analyzer_id: "transport_disruption", analyzer_version: "1" },
    workspace_id: "scn-shipment-1", decision_variant_id: "variant-1", current_run_id: "run-1",
    current_dossier_version: version, recommended_candidate_id: "REC-2", source: "trace_workflow",
    approval: recorded ? { candidate_id: "REC-2", dossier_version: version, audit_id: 71 } : null,
    rejection: null,
    execution: state === "EXECUTED_SIMULATED" ? {
      source: "simulated", executed_by: "approver-1", executed_at: "2026-11-02T10:15:00Z",
    } : null,
    withdrawal: null,
  };
}

function render(state: DecisionRecord["state"], role: "planner" | "approver" = "approver", record = dossier()): string {
  return renderToStaticMarkup(<DossierPresentation
    decision={decision(state)} dossier={record} role={role} candidate="REC-2" comment="Reviewed" reason="" error={null}
    onAudit={() => undefined} onCandidateChange={() => undefined} onCommentChange={() => undefined}
    onReasonChange={() => undefined} onApprove={() => undefined} onReject={() => undefined} onExecute={() => undefined}
  />);
}

describe("decision dossier presentation", () => {
  it("puts the recommendation and rationale first in a pending-approval dossier", () => {
    const html = render("PENDING_APPROVAL");
    expect(html).toContain("Decision dossier");
    expect(html).toContain("scn-shipment-1");
    expect(html).toContain("PENDING APPROVAL");
    expect(html).toContain(version);
    expect(html).toContain("FINAL RECOMMENDATION");
    expect(html).toContain("REC-2");
    expect(html).toContain("Supply Option");
    expect(html).toContain("280 units");
    expect(html).toContain("Day 9");
    expect(html).toContain("Day 12");
    expect(html).toContain("Performance rank");
    expect(html).toContain("9/9 rules passed");
    expect(html).toContain("FAST-1 ranks first but fails GDP-PARTNER-01");
    expect(html).toContain("Approve decision");
    expect(html).toContain("approval-comment");
  });

  it("shows every rule for a higher-ranked non-compliant candidate and opens its failures", () => {
    const html = render("PENDING_APPROVAL");
    expect(html).toContain("FAST-1 rank: 1");
    expect(html).toContain("Not eligible");
    expect(html).toContain("8/9 rules passed");
    expect(html).toContain("FAST-1 fails GDP-PARTNER-01: supplier SUPPLIER-X is not qualified");
    expect(html).toContain("FAST-1 passes GDP-TEMP-01: requirement satisfied");
    expect(ruleIds.every((ruleId) => html.includes(ruleId))).toBe(true);
    expect(html).toContain("open=\"\"");
    expect(html).toContain("REC-2 is the highest-ranked compliant candidate");
  });

  it("preserves provenance labels, readable disruption facts, and expandable technical fields", () => {
    const html = render("PENDING_APPROVAL");
    expect(html).toContain("Affected Shipment ID");
    expect(html).toContain("SHIP-INS-1");
    expect(html).toContain("Provided");
    expect(html).toContain("Verified");
    expect(html).toContain("Derived");
    expect(html).toContain("Prepared data");
    expect(html).toContain("Not available");
    expect(html).toContain("Source · User Input");
    expect(html).toContain("Source · Simulated");
    expect(html).toContain("Technical details");
    expect(html).toContain("affected_shipment_id");
    expect(html).toContain("Detailed calculations, all impact metrics and provenance");
  });

  it("makes unavailable cost information explicit without inventing a value", () => {
    const html = render("PENDING_APPROVAL");
    expect(html).toContain("No cost estimate is available");
    expect(html).toContain("REC-2 cost: not available");
    expect(html).toContain("Not provided");
    expect(html).toContain("no cost estimate");
  });

  it("shows recorded approval for approved and executed decisions, with execution as a separate action", () => {
    const approved = render("APPROVED");
    expect(approved).toContain("Approval recorded");
    expect(approved).toContain("audit entry #71");
    expect(approved).not.toContain("Approve decision");
    expect(approved).toContain("Run sandbox execution");

    const executed = render("EXECUTED_SIMULATED");
    expect(executed).toContain("Sandbox execution recorded");
    expect(executed).toContain("Approved · sandbox execution");
    expect(executed).toContain("approver-1");
    expect(executed).not.toContain("Approve decision");
    expect(executed).not.toContain("Run sandbox execution");
  });

  it("keeps approval controls restricted to approvers and does not offer execution while pending", () => {
    const planner = render("PENDING_APPROVAL", "planner");
    expect(planner).toContain("An approver must review this decision");
    expect(planner).not.toContain("Approve decision");
    expect(planner).not.toContain("approval-comment");
    expect(planner).not.toContain("Run sandbox execution");

    const pendingApprover = render("PENDING_APPROVAL", "approver");
    expect(pendingApprover).toContain("Approve decision");
    expect(pendingApprover).not.toContain("Run sandbox execution");
    expect(pendingApprover).toContain("Approval and sandbox execution are separate recorded actions.");
  });
});
