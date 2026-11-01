// TRACE dashboard shell (Phase 5 batch 1; Technical Design §10.2; ADR-13: view-state navigation, no router).
// Views: login → intake → status → workspace (once routed) → dossier → audit. No deep links and no scenario list
// (ADR-20): the IDs this session creates or opens are kept in memory.

import { useEffect, useState } from "react";

import { Disclaimer, SimulatedBadge } from "./components/common";
import { showsSimulatedBadge, sourcesIn } from "./lib/rules";
import { AuditScreen } from "./screens/AuditScreen";
import { DossierScreen } from "./screens/DossierScreen";
import { IntakeScreen } from "./screens/IntakeScreen";
import { LoginScreen } from "./screens/LoginScreen";
import { StatusScreen } from "./screens/StatusScreen";
import { WorkspaceScreen } from "./screens/WorkspaceScreen";
import { SessionProvider, useSession } from "./session/SessionContext";

type View = "intake" | "status" | "workspace" | "dossier" | "audit";

function Dashboard() {
  const { session, api, signOut } = useSession();
  const [view, setView] = useState<View>("intake");
  const [decisionId, setDecisionId] = useState<string | null>(null);
  const [opened, setOpened] = useState<string[]>([]);
  const [routed, setRouted] = useState(false);
  const [simulated, setSimulated] = useState(false);

  useEffect(() => {
    if (!decisionId || !session) return;
    // The badge reflects the records on screen: the scenario's facts and the decision's current run (FR-UI-14).
    (async () => {
      const scenario = await api.getScenario(decisionId);
      setRouted(scenario.decision.workspace_id !== null);
      const run = scenario.decision.current_run_id ? await api.run(scenario.decision.current_run_id) : null;
      setSimulated(showsSimulatedBadge([...sourcesIn(scenario.facts), ...sourcesIn(run?.outputs ?? null)]));
    })().catch(() => setSimulated(false));
  }, [api, decisionId, session, view]);

  if (!session) return <LoginScreen />;

  function open(id: string) {
    setDecisionId(id);
    setOpened((list) => (list.includes(id) ? list : [...list, id]));
    setView("status");
  }

  const tabs: [View, string, boolean][] = [
    ["intake", "New scenario", true],
    ["status", "Disruption", !!decisionId],
    ["workspace", "Workspace", !!decisionId && routed],
    ["dossier", "Dossier & approval", !!decisionId && routed],
    ["audit", "Audit trail", !!decisionId],
  ];

  return (
    <div className="app">
      <header className="top">
        <strong className="brand">TRACE</strong>
        <nav>
          {tabs.map(([key, text, enabled]) => (
            <button key={key} type="button" disabled={!enabled} className={view === key ? "tab active" : "tab"}
                    onClick={() => setView(key)}>{text}</button>
          ))}
        </nav>
        {opened.length > 1 ? (
          <select value={decisionId ?? ""} onChange={(e) => open(e.target.value)} aria-label="Open decision">
            {opened.map((id) => <option key={id} value={id}>{id}</option>)}
          </select>
        ) : null}
        <SimulatedBadge show={simulated} />
        <span className="user">{session.user_id} · {session.role} <span className="muted small">(demo auth)</span></span>
        <button type="button" className="secondary" onClick={() => { api.logout().catch(() => undefined); signOut(); }}>Sign out</button>
      </header>
      <main>
        {view === "intake" ? <IntakeScreen onSubmitted={open} /> : null}
        {view === "status" && decisionId ? <StatusScreen scenarioId={decisionId} onWorkspace={() => setView("workspace")} /> : null}
        {view === "workspace" && decisionId ? <WorkspaceScreen workspaceId={decisionId} onDossier={() => setView("dossier")} /> : null}
        {view === "dossier" && decisionId ? <DossierScreen decisionId={decisionId} onAudit={() => setView("audit")} /> : null}
        {view === "audit" && decisionId ? <AuditScreen decisionId={decisionId} /> : null}
      </main>
      <Disclaimer />
    </div>
  );
}

export default function App() {
  return (
    <SessionProvider>
      <Dashboard />
    </SessionProvider>
  );
}
