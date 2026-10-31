"""SQLite database and transactions (Technical Design §8.1 to §8.5; ADR-05, ADR-06, ADR-07, owner-approved 2026-11-01).

One local file through the standard-library `sqlite3` (or `:memory:` in tests),
with the audit log in the same database, so state, runs, and audit entries of
one use case commit together or not at all (FR-AUD-04, FR-ORC-09). Records are
canonical contract JSON; queryable fields are typed columns. Triggers make the
history tables immutable and the audit log append-only (FR-AUD-03), and the
baseline variant can never be updated. One decision may be open per affected
shipment (FR-SEN-15, partial unique index).

`transaction()` opens `BEGIN IMMEDIATE`, commits on success, and rolls back on
any exception. A single connection guarded by a lock serves the single worker
(ADR-08).
"""

import sqlite3
import threading
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1
IMMUTABLE = ("facts", "evidence_records", "evidence_verifications", "workspaces", "runs", "approvals", "rejections",
             "executions", "withdrawals", "audit_entries")
OPEN_STATES = ("RECEIVED", "NEEDS_CLARIFICATION", "COVERAGE_UNAVAILABLE", "DETECTED", "ASSESSED",
               "OPTIONS_GENERATED", "COMPLIANCE_CHECKED", "PENDING_APPROVAL", "APPROVED")

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS scenarios (
    scenario_id TEXT PRIMARY KEY, input_hash TEXT NOT NULL, scenario_json TEXT NOT NULL,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS facts (
    fact_id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id), name TEXT NOT NULL,
    fact_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS facts_by_scenario ON facts (scenario_id, name);
CREATE TABLE IF NOT EXISTS evidence_records (
    evidence_id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id),
    supersedes TEXT REFERENCES evidence_records(evidence_id), record_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence_verifications (
    verification_id TEXT PRIMARY KEY, evidence_id TEXT NOT NULL UNIQUE REFERENCES evidence_records(evidence_id),
    verified_by TEXT NOT NULL, verified_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY REFERENCES scenarios(scenario_id), state TEXT NOT NULL,
    affected_shipment_id TEXT, workspace_id TEXT, decision_variant_id TEXT, current_run_id TEXT,
    current_dossier_version TEXT, recommended_candidate_id TEXT, record_json TEXT NOT NULL,
    row_version INTEGER NOT NULL, updated_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_decision_per_shipment ON decisions (affected_shipment_id)
    WHERE affected_shipment_id IS NOT NULL AND state IN ({", ".join(f"'{s}'" for s in OPEN_STATES)});
CREATE TABLE IF NOT EXISTS workspaces (
    workspace_id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL UNIQUE REFERENCES scenarios(scenario_id),
    baseline_variant_id TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS variants (
    variant_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    position INTEGER NOT NULL, is_baseline INTEGER NOT NULL, variant_json TEXT NOT NULL,
    row_version INTEGER NOT NULL, UNIQUE (workspace_id, position));
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, variant_id TEXT NOT NULL REFERENCES variants(variant_id), sequence INTEGER NOT NULL,
    dossier_version TEXT NOT NULL, run_json TEXT NOT NULL, UNIQUE (variant_id, sequence));
CREATE TABLE IF NOT EXISTS approvals (decision_id TEXT PRIMARY KEY REFERENCES decisions(decision_id), record_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rejections (decision_id TEXT PRIMARY KEY REFERENCES decisions(decision_id), record_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS executions (decision_id TEXT PRIMARY KEY REFERENCES decisions(decision_id), record_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS withdrawals (decision_id TEXT PRIMARY KEY REFERENCES decisions(decision_id), record_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_entries (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT, decision_id TEXT, timestamp TEXT NOT NULL, action TEXT NOT NULL,
    entry_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS audit_by_decision ON audit_entries (decision_id, audit_id);
CREATE TRIGGER IF NOT EXISTS baseline_is_immutable BEFORE UPDATE ON variants WHEN OLD.is_baseline = 1
    BEGIN SELECT RAISE(ABORT, 'immutable: baseline variant'); END;
""" + "".join(f"""
CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT, 'immutable: {table}'); END;
CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'immutable: {table}'); END;
""" for table in IMMUTABLE)


class Database:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._lock = threading.RLock()
        self.connection = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self._finalizer = weakref.finalize(self, self.connection.close)  # closed when the database goes away
        for pragma in ("PRAGMA foreign_keys=ON", "PRAGMA busy_timeout=5000"):
            self.connection.execute(pragma)
        if str(path) != ":memory:":
            self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript(SCHEMA)
        if self.connection.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 0:
            self.connection.execute("INSERT INTO schema_version VALUES (?)", (SCHEMA_VERSION,))

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One use case's writes (and its audit entries), all or nothing."""
        with self._lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            self.connection.execute("COMMIT")

    def read(self) -> sqlite3.Connection:
        return self.connection

    def close(self) -> None:
        self._finalizer()
