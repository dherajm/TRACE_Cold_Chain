import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { AuditEntry } from "../api/types";
import { AuditEvent } from "./AuditScreen";

const approval: AuditEntry = {
  audit_id: 24,
  timestamp: "2026-11-03T10:12:30+00:00",
  decision_id: "scn-demo-1",
  actor: "approver-1",
  action: "approval.granted",
  previous_state: "PENDING_APPROVAL",
  new_state: "APPROVED",
  input_summary: "candidate OPT-A; comment: Reviewed recovery plan",
  output_summary: "",
  variant_id: "variant-1",
  run_id: "run-1",
  dossier_version: "a".repeat(64),
  source: "user_input",
  rule_set_version: "gdp-demo-v2",
  analyzer_id: "transport_disruption",
  analyzer_version: "1",
  authoritative: null,
  model_name: null,
};

const execution: AuditEntry = {
  ...approval,
  audit_id: 25,
  timestamp: "2026-11-03T10:13:00+00:00",
  action: "execution.simulated",
  previous_state: "APPROVED",
  new_state: "EXECUTED_SIMULATED",
  input_summary: "",
};

describe("persisted audit event presentation", () => {
  it("renders the recorded action, actor, UTC timestamp, transition and related IDs", () => {
    const html = renderToStaticMarkup(<AuditEvent entry={approval} />);
    expect(html).toContain("Approval recorded");
    expect(html).toContain("By <strong>approver-1</strong>");
    expect(html).toContain("03 Nov 2026, 10:12:30 UTC");
    expect(html).toContain("Pending Approval → Approved");
    expect(html).toContain("Decision <code>scn-demo-1</code>");
    expect(html).toContain("candidate OPT-A; comment: Reviewed recovery plan");
    expect(html).toContain("scn-demo-1");
    expect(html).toContain("variant-1");
    expect(html).toContain("run-1");
    expect(html).toContain("a".repeat(64));
  });

  it("labels the simulated backend terminal state as sandbox execution", () => {
    const html = renderToStaticMarkup(<AuditEvent entry={execution} />);
    expect(html).toContain("Sandbox execution recorded");
    expect(html).toContain("Approved → Sandbox execution");
  });
});
