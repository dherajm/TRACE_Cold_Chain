"""Typed reads and writes (Technical Design §8.7). No business rules; imported only by the orchestrator.

Records are stored as canonical contract JSON. The decision row changes only
through `update_decision_guarded`, which requires the state and row version the
caller read (FR-ORC-09: `rowcount == 0` means a concurrent modification).
"""

import json
import sqlite3
from typing import Any

from app.models.audit import AuditEntry
from app.models.evidence import EvidenceRecord
from app.models.facts import Fact
from app.models.workspace import Run, Variant
from app.orchestrator.persistence.database import OPEN_STATES


class ConcurrentModification(RuntimeError):
    code = "CONCURRENT_MODIFICATION"


def _json(model: Any) -> str:
    return json.dumps(model.model_dump(mode="json") if hasattr(model, "model_dump") else model, sort_keys=True,
                      ensure_ascii=False)


# --- Scenarios and facts ------------------------------------------------------------------------------------------


def insert_scenario(tx: sqlite3.Connection, scenario_id: str, input_hash: str, scenario_json: str, created_by: str,
                    created_at: str) -> None:
    tx.execute("INSERT INTO scenarios VALUES (?, ?, ?, ?, ?)", (scenario_id, input_hash, scenario_json, created_by, created_at))


def update_scenario(tx: sqlite3.Connection, scenario_id: str, scenario_json: str) -> None:
    tx.execute("UPDATE scenarios SET scenario_json = ? WHERE scenario_id = ?", (scenario_json, scenario_id))


def load_scenario_row(db: sqlite3.Connection, scenario_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM scenarios WHERE scenario_id = ?", (scenario_id,)).fetchone()  # type: ignore[no-any-return]


def insert_facts(tx: sqlite3.Connection, scenario_id: str, facts: list[Fact]) -> None:
    tx.executemany("INSERT OR IGNORE INTO facts VALUES (?, ?, ?, ?)",
                   [(f.fact_id, scenario_id, f.name, _json(f)) for f in facts])


# --- Evidence -----------------------------------------------------------------------------------------------------


def insert_evidence(tx: sqlite3.Connection, scenario_id: str, record: EvidenceRecord) -> None:
    tx.execute("INSERT INTO evidence_records VALUES (?, ?, ?, ?)",
               (record.evidence_id, scenario_id, record.supersedes, _json(record)))


def evidence_scenario(db: sqlite3.Connection, evidence_id: str) -> str | None:
    row = db.execute("SELECT scenario_id FROM evidence_records WHERE evidence_id = ?", (evidence_id,)).fetchone()
    return None if row is None else row[0]  # type: ignore[no-any-return]


def insert_verification(tx: sqlite3.Connection, verification_id: str, evidence_id: str, verified_by: str,
                        verified_at: str) -> None:
    tx.execute("INSERT INTO evidence_verifications VALUES (?, ?, ?, ?)", (verification_id, evidence_id, verified_by, verified_at))


def load_evidence(db: sqlite3.Connection, scenario_id: str) -> list[tuple[EvidenceRecord, tuple[str, str] | None]]:
    """Each stored record with its verification (verified_by, verified_at), if any (ADR-31)."""
    rows = db.execute(
        "SELECT r.record_json, v.verified_by, v.verified_at FROM evidence_records r LEFT JOIN evidence_verifications v "
        "ON v.evidence_id = r.evidence_id WHERE r.scenario_id = ? ORDER BY r.rowid", (scenario_id,)).fetchall()
    return [(EvidenceRecord.model_validate_json(r[0]), None if r[1] is None else (r[1], r[2])) for r in rows]


# --- Decisions ----------------------------------------------------------------------------------------------------


def insert_decision(tx: sqlite3.Connection, record: dict[str, Any], affected_shipment_id: str | None, now: str) -> None:
    tx.execute("INSERT INTO decisions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
               (record["decision_id"], record["state"], affected_shipment_id, record["workspace_id"],
                record["decision_variant_id"], record["current_run_id"], record["current_dossier_version"],
                record["recommended_candidate_id"], _json(record), now))


def load_decision(db: sqlite3.Connection, decision_id: str) -> tuple[dict[str, Any], int] | None:
    row = db.execute("SELECT record_json, row_version FROM decisions WHERE decision_id = ?", (decision_id,)).fetchone()
    return None if row is None else (json.loads(row[0]), row[1])


def update_decision_guarded(tx: sqlite3.Connection, record: dict[str, Any], *, expected_state: str,
                            expected_row_version: int, now: str) -> None:
    cursor = tx.execute(
        "UPDATE decisions SET state = ?, workspace_id = ?, decision_variant_id = ?, current_run_id = ?, "
        "current_dossier_version = ?, recommended_candidate_id = ?, record_json = ?, row_version = row_version + 1, "
        "updated_at = ? WHERE decision_id = ? AND state = ? AND row_version = ?",
        (record["state"], record["workspace_id"], record["decision_variant_id"], record["current_run_id"],
         record["current_dossier_version"], record["recommended_candidate_id"], _json(record), now,
         record["decision_id"], expected_state, expected_row_version))
    if cursor.rowcount != 1:
        raise ConcurrentModification(f"decision {record['decision_id']} changed concurrently (FR-ORC-09)")


def open_decision_for_shipment(db: sqlite3.Connection, shipment_id: str) -> str | None:
    row = db.execute(f"SELECT decision_id FROM decisions WHERE affected_shipment_id = ? AND state IN "
                     f"({', '.join('?' for _ in OPEN_STATES)})", (shipment_id, *OPEN_STATES)).fetchone()
    return None if row is None else row[0]  # type: ignore[no-any-return]


def insert_outcome(tx: sqlite3.Connection, table: str, decision_id: str, record: dict[str, Any]) -> None:
    if table not in ("approvals", "rejections", "executions", "withdrawals"):
        raise ValueError(table)
    tx.execute(f"INSERT INTO {table} VALUES (?, ?)", (decision_id, _json(record)))


# --- Workspaces, variants, runs ---------------------------------------------------------------------------------------


def insert_workspace(tx: sqlite3.Connection, workspace_id: str, scenario_id: str, baseline_variant_id: str, now: str) -> None:
    tx.execute("INSERT INTO workspaces VALUES (?, ?, ?, ?)", (workspace_id, scenario_id, baseline_variant_id, now))


def insert_variant(tx: sqlite3.Connection, workspace_id: str, variant: Variant) -> None:
    position = tx.execute("SELECT COUNT(*) FROM variants WHERE workspace_id = ?", (workspace_id,)).fetchone()[0]
    tx.execute("INSERT INTO variants VALUES (?, ?, ?, ?, ?, 1)",
               (variant.variant_id, workspace_id, position, int(variant.is_baseline), _json(variant)))


def update_variant(tx: sqlite3.Connection, variant: Variant) -> None:
    tx.execute("UPDATE variants SET variant_json = ?, row_version = row_version + 1 WHERE variant_id = ?",
               (_json(variant), variant.variant_id))


def load_variants(db: sqlite3.Connection, workspace_id: str) -> list[Variant]:
    rows = db.execute("SELECT variant_json FROM variants WHERE workspace_id = ? ORDER BY position", (workspace_id,)).fetchall()
    return [Variant.model_validate_json(r[0]) for r in rows]


def load_workspace_row(db: sqlite3.Connection, workspace_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,)).fetchone()  # type: ignore[no-any-return]


def insert_run(tx: sqlite3.Connection, run: Run) -> None:
    tx.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
               (run.run_id, run.variant_id, run.sequence, run.dossier_version, _json(run)))


def load_run(db: sqlite3.Connection, run_id: str) -> Run | None:
    row = db.execute("SELECT run_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    return None if row is None else Run.model_validate_json(row[0])


def latest_run(db: sqlite3.Connection, variant_id: str) -> Run | None:
    row = db.execute("SELECT run_json FROM runs WHERE variant_id = ? ORDER BY sequence DESC LIMIT 1", (variant_id,)).fetchone()
    return None if row is None else Run.model_validate_json(row[0])


# --- Audit (append only) ----------------------------------------------------------------------------------------------


def next_audit_id(tx: sqlite3.Connection) -> int:
    row = tx.execute("SELECT seq FROM sqlite_sequence WHERE name = 'audit_entries'").fetchone()
    return 1 if row is None else int(row[0]) + 1


def insert_audit(tx: sqlite3.Connection, entry: AuditEntry) -> None:
    tx.execute("INSERT INTO audit_entries (audit_id, decision_id, timestamp, action, entry_json) VALUES (?, ?, ?, ?, ?)",
               (entry.audit_id, entry.decision_id, entry.timestamp, entry.action, _json(entry)))


def load_audit(db: sqlite3.Connection, decision_id: str | None = None) -> list[AuditEntry]:
    if decision_id is None:
        rows = db.execute("SELECT entry_json FROM audit_entries ORDER BY audit_id").fetchall()
    else:
        rows = db.execute("SELECT entry_json FROM audit_entries WHERE decision_id = ? ORDER BY audit_id", (decision_id,)).fetchall()
    return [AuditEntry.model_validate_json(r[0]) for r in rows]
