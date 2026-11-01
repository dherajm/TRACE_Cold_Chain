# Offline smoke checklist (Technical Design §14.4, spec §12)

A manual end-to-end pass through the browser. Run it before a demo and after frontend changes.

## Setup

1. Export the environment from your local `.env` (names in `.env.example`; values are never committed). Keep `TRACE_LLM_ENABLED=false`.
2. Backend: `cd backend && uvicorn app.main:app --host 127.0.0.1 --port 8000`.
3. Frontend: `cd frontend && npm run dev`, then open `http://localhost:5173` (the CORS origin is `localhost`, not `127.0.0.1`).
4. Disconnect the network to prove the prototype runs offline.

## Checks

| # | Step | Expected |
|---|---|---|
| 1 | Sign in as the planner | Header shows the user, role, and "demo auth"; disclaimer at the bottom |
| 2 | Intake: load the insulin example, submit | Disruption view: state `PENDING_APPROVAL`, facts with basis labels; no SIMULATED badge (all user input) |
| 3 | Workspace: baseline | Chart with dashed safety-stock line; days of cover 10 days, breach Day 9, stock-out Day 11, 420 unmet |
| 4 | Workspace: recovery options | Ranks B, A, C; OPT-A recommended; OPT-B not compliant (supplier not qualified) in the compliance matrix |
| 5 | Controls | Disabled controls show a reason; the baseline is locked |
| 6 | New variant, set `daily_demand` to 500, Apply | Run 2: breach Day 7, stock-out Day 9, 1,300 unmet; changed rows highlighted (AC-38) |
| 7 | "Why?" on any derived value | Panel shows rule, version, inputs with bases |
| 8 | Compare the baseline and the variant | Input difference `daily_demand`; candidates side by side |
| 9 | Dossier as the planner | Sections with claims and bases; Approve and Reject disabled with a note that an approver is needed |
| 10 | Sign out, sign in as the approver, open the decision by ID | Approve enabled for the recommended candidate; Reject needs a reason |
| 11 | Approve, then Execute (simulated) | State `APPROVED`, then `EXECUTED_SIMULATED` |
| 12 | Audit trail | Append-only entries from submission to `execution.simulated`, including refused attempts |
| 13 | Load the TF-1 example | Transport analysis with simulated estimates; SIMULATED DATA badge shown |
| 14 | Stop the backend and click anything | `NETWORK_ERROR` banner, no stack trace |
