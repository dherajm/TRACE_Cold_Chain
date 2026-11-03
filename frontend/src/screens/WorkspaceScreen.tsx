// The simulation workspace (Phase 5 batches 3 to 5; FR-WS-03 to FR-WS-12, FR-UI-08 to FR-UI-10): variants, the
// control catalog, recalculation, changed outputs, comparison, reset, and the decision variant. Outputs come only
// from the server's runs; while a run is pending, outputs are marked as recalculating (FR-WS-04).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ComparisonView, EvaluatedControl, InputSchemaField, Run, ScenarioView, TraceEntry, WorkspaceView } from "../api/types";
import { Card, ErrorBanner, Loading, WhyPanel } from "../components/common";
import { WorkspaceComparison } from "../components/WorkspaceComparison";
import { ComplianceResults, InventoryRisk, RecoveryOptions } from "../components/workspace";
import { debounce } from "../lib/debounce";
import { label } from "../lib/format";
import { LatestRequest } from "../lib/latestRequest";
import { variantInputDescription } from "../lib/workspaceComparison";
import { useSession } from "../session/SessionContext";

export function WorkspaceScreen({ workspaceId, onDossier }: { workspaceId: string; onDossier: () => void }) {
  const { api } = useSession();
  const [workspace, setWorkspace] = useState<WorkspaceView | null>(null);
  const [scenarioName, setScenarioName] = useState<string | null>(null);
  const [schema, setSchema] = useState<InputSchemaField[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [why, setWhy] = useState<TraceEntry | null>(null);
  const [comparison, setComparison] = useState<ComparisonView | null>(null);
  const [variantComparisons, setVariantComparisons] = useState<Record<string, ComparisonView | null>>({});
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const latest = useRef(new LatestRequest());

  const load = useCallback(async () => {
    const view = await api.workspace(workspaceId);
    setWorkspace(view);
    setSelected((current) => current ?? view.workspace.decision_variant_id);
    setVariantComparisons({});
    const pairComparisons = await Promise.all(view.variants
      .filter((v) => !v.is_baseline)
      .map(async (v) => {
        try {
          return [v.variant_id, await api.compare(workspaceId, [view.workspace.baseline_variant_id, v.variant_id])] as const;
        } catch {
          return [v.variant_id, null] as const;
        }
      }));
    setVariantComparisons(Object.fromEntries(pairComparisons));
    const decision = await api.decision(workspaceId);
    if (decision.current_run_id) {
      const run = await api.run(decision.current_run_id);
      setRuns((all) => ({ ...all, [run.variant_id]: all[run.variant_id] ?? run }));
    }
  }, [api, workspaceId]);

  useEffect(() => {
    load().catch(setError);
    api.analyzers().then((list) => setSchema(list[0]?.input_schema ?? [])).catch(setError);
    api.getScenario(workspaceId).then((scenario: ScenarioView) => {
      const name = scenario.scenario_subtype ?? scenario.scenario_type;
      setScenarioName(name ? label(name).replace(/\b\w/g, (character) => character.toUpperCase()) : null);
    }).catch(() => setScenarioName(null));
  }, [api, load]);

  const run = selected ? runs[selected] : undefined;
  const variant = workspace?.variants.find((v) => v.variant_id === selected);

  const apply = useMemo(() => debounce((edits: { input_name: string; value: unknown }[]) => {
    if (!selected) return;
    const stillLatest = latest.current.start(selected);
    setPending(true);
    setError(null);
    setComparison(null);
    const units = Object.fromEntries(schema.map((f) => [f.name, f.unit]));
    api.editVariant(workspaceId, selected, edits.map((e) => ({
      input_name: e.input_name, value: e.value, unit: units[e.input_name] ?? null, as_assumption: false,
      rationale: null, evidence_ids: [],
    })))
      .then((next) => {
        if (stillLatest()) setRuns((all) => ({ ...all, [next.variant_id]: next }));  // EC-WS-04
        return load();
      })
      .catch((caught) => { if (stillLatest()) setError(caught); })  // FR-WS-05: the last run stays current
      .finally(() => { if (stillLatest()) setPending(false); });
  }), [api, load, schema, selected, workspaceId]);

  async function act(action: () => Promise<Run | unknown>) {
    setError(null);
    setPending(true);
    setComparison(null);
    try {
      const result = await action();
      if (result && typeof result === "object" && "run_id" in result) {
        const next = result as Run;
        setRuns((all) => ({ ...all, [next.variant_id]: next }));
      }
      await load();
    } catch (caught) {
      setError(caught);
    } finally {
      setPending(false);
    }
  }

  // A variant's run is known once it was created, edited, or reset in this session, or when it is the decision
  // variant (no run-list endpoint: FR-API-21 is Should). Otherwise the tab prompts to edit or reset.
  const selectVariant = (id: string) => setSelected(id);

  if (!workspace) return <><ErrorBanner error={error} /><p className="muted">Loading workspace…</p></>;
  const facts = run?.effective_input_snapshot.facts ?? [];
  const isDecision = selected === workspace.workspace.decision_variant_id;
  const selectedName = variant?.name ?? "Select a variant";
  const variantState = variant?.is_baseline ? (isDecision ? "Decision baseline" : "Baseline")
    : isDecision ? "Decision variant" : "What-if variant";

  return (
    <div className="workspace">
      <section className="workspace-heading">
        <div>
          <p className="eyebrow">DECISION SUPPORT · WORKSPACE</p>
          <h1>{scenarioName ?? "Disruption response"}</h1>
          <p className="workspace-subtitle">Explore recovery scenarios, understand inventory exposure, and review the evidence behind each outcome.</p>
        </div>
        <div className="workspace-context">
          <span className="context-label">ACTIVE VARIANT</span>
          <strong>{selectedName}</strong>
          <span className={`status-pill ${variant?.is_baseline ? "status-baseline" : isDecision ? "status-decision" : "status-variant"}`}>
            {variantState}
          </span>
          <span className="scenario-id">Scenario ID · {workspaceId}</span>
        </div>
      </section>
      <Card title="Scenario variants" actions={<button type="button" onClick={onDossier}>Decision dossier</button>}>
        <div className="tabs">
          {workspace.variants.map((v) => (
            <button key={v.variant_id} type="button" className={[
              "tab", v.variant_id === selected ? "active" : "", v.is_baseline ? "variant-tab-baseline" : "",
            ].filter(Boolean).join(" ")}
                    onClick={() => selectVariant(v.variant_id)}>
              <span className="variant-tab-content">
                <span className="variant-tab-title">{v.is_baseline ? "Baseline" : v.name}</span>
                <span className={`variant-state-badge ${v.is_baseline ? "baseline-state-badge" : "whatif-state-badge"}`}>
                  {v.is_baseline ? "Decision baseline" : "What-if variant"}
                </span>
                <span className="variant-tab-description">
                  {variantInputDescription(v.is_baseline, variantComparisons[v.variant_id])}
                </span>
              </span>
            </button>
          ))}
          <button type="button" className="secondary" disabled={!selected || workspace.variants.length >= 10}
                  onClick={() => act(async () => {
                    const made = await api.createVariant(workspaceId, selected as string, `Variant ${workspace.variants.length}`);
                    setSelected(made.variant.variant_id);
                    return made.run;
                  })}>+ New variant from this</button>
        </div>
        <div className="row">
          {variant && !variant.is_baseline ? (
            <button type="button" className="secondary" onClick={() => act(() => api.resetVariant(workspaceId, variant.variant_id))}>
              Reset to baseline</button>
          ) : null}
          {!isDecision && run ? (
            <button type="button" className="secondary"
                    onClick={() => act(() => api.setDecisionVariant(workspaceId, selected as string))}>Use as decision variant</button>
          ) : null}
          {run ? <span className="muted small">Run {run.sequence} · dossier {run.dossier_version.slice(0, 12)}…</span> : null}
        </div>
        <ErrorBanner error={error} />
      </Card>

      <div className="grid two">
        {/* Re-created per variant and run, so every field shows the inputs of the run on screen. */}
        <div className="workspace-controls">
          <div className="section-intro">
            <p className="eyebrow">SCENARIO DESIGN</p>
            <h2>Adjust operating assumptions</h2>
            <p>Changes recalculate the impact and recovery options for <strong>{selectedName}</strong>.</p>
          </div>
          <Controls key={`${selected}:${run?.run_id ?? "none"}`} controls={workspace.controls} facts={facts}
                    locked={!!variant?.is_baseline} onApply={apply} />
        </div>
        <div className="stack">
          <div className="results-heading">
            <div><p className="eyebrow">IMPACT & RESPONSE</p><h2>Decision overview</h2></div>
            <span className="active-variant">{selectedName}</span>
          </div>
          {pending ? <Loading what="outputs" /> : null}
          {!run ? <p className="muted">Edit or reset this variant to run it.</p> : (
            <div className={pending ? "stale" : ""}>
              <RecoveryOptions run={run} onWhy={(id) => setWhy(run.trace.find((t) => t.trace_id === id) ?? null)} />
              <InventoryRisk run={run} facts={facts}
                             onWhy={(id) => setWhy(run.trace.find((t) => t.trace_id === id) ?? null)} />
              <ComplianceResults run={run} />
            </div>
          )}
        </div>
      </div>

      <Card title="Baseline and variant comparison">
        <p className="muted small comparison-guidance">Select 2–4 variants. TRACE compares effective inputs, inventory exposure, candidate performance, compliance, and recommendation.</p>
        <div className="row">
          {workspace.variants.map((v) => (
            <label key={v.variant_id} className="check">
              <input type="checkbox" checked={compareIds.includes(v.variant_id)}
                     onChange={(e) => setCompareIds((ids) => e.target.checked ? [...ids, v.variant_id] : ids.filter((x) => x !== v.variant_id))} />
              {v.name}
            </label>
          ))}
          <button type="button" disabled={compareIds.length < 2 || compareIds.length > 4}
                  onClick={() => {
                    setError(null);
                    setComparison(null);
                    api.compare(workspaceId, compareIds).then(setComparison).catch(setError);
                  }}>Compare</button>
        </div>
        {comparison ? <div className="comparison-results"><WorkspaceComparison
          view={comparison}
          names={Object.fromEntries(workspace.variants.map((v) => [v.variant_id, v.name]))}
          units={Object.fromEntries(schema.map((field) => [field.name, field.unit]))}
        /></div> : null}
      </Card>
      <WhyPanel entry={why} onClose={() => setWhy(null)} />
    </div>
  );
}
function Controls({ controls, facts, locked, onApply }: {
  controls: EvaluatedControl[]; facts: { name: string; value: unknown }[]; locked: boolean;
  onApply: (edits: { input_name: string; value: unknown }[]) => void;
}) {
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const current = Object.fromEntries(facts.map((f) => [f.name, f.value]));
  return (
    <Card title="Controls">
      {locked ? <p className="muted">The baseline is immutable. Create a variant to change inputs.</p> : null}
      {controls.map((control) => (
        <fieldset key={control.control_id} disabled={!control.enabled || locked} className="control">
          <legend>{control.label}</legend>
          {!control.enabled ? <p className="muted small">{disabledControlMessage(control)}</p> : (
            <>
              {control.sets.filter((name, i, all) => all.indexOf(name) === i).map((name) => (
                <label key={name} className="field">
                  <code>{name}</code>
                  <input aria-label={name} defaultValue={name in current ? JSON.stringify(current[name]) : ""}
                         placeholder={name in current ? "" : "not set"}
                         onChange={(e) => setDrafts((d) => ({ ...d, [name]: e.target.value }))} />
                </label>
              ))}
              {control.element_scope ? (
                <p className="muted small">Enabled for: {Object.entries(control.element_scope).filter(([, on]) => on).map(([e]) => e).join(", ")}</p>
              ) : null}
              <button type="button" className="secondary" aria-label={`Apply ${control.label}`} onClick={() => {
                const edits = control.sets.filter((name) => name in drafts).map((name) => {
                  const text = drafts[name];
                  let value: unknown = text;
                  try { value = JSON.parse(text); } catch { /* plain text stays a string */ }
                  return { input_name: name, value };
                });
                if (edits.length) onApply(edits);
              }}>Apply</button>
            </>
          )}
        </fieldset>
      ))}
    </Card>
  );
}

function disabledControlMessage(control: EvaluatedControl): string {
  if (control.mvp_status === "deferred") return "Not available in this assessment.";
  if (control.mvp_status === "unsupported") return "This input is not supported in this workflow.";
  return control.disabled_reason ?? "This control is not available in this assessment.";
}
