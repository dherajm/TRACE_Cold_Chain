"""Contract boundary of the Evidence Manager: `_EvidenceRecord` -> `EvidenceRecord` (AGENT_CONTRACTS.md §9.3).

The record's `source` was set at creation by the established rule (client
submissions `user_input`, simulated-adapter records `simulated`); it is copied,
never recomputed.
"""

from app.evidence.validation import _EvidenceRecord
from app.models.evidence import EvidenceClaim, EvidenceRecord


def to_evidence_record(record: _EvidenceRecord) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=record.evidence_id, source_type=record.source_type, source_reference=record.source_reference,
        locator=record.locator, locator_unavailable_reason=record.locator_unavailable_reason,
        published_at=record.published_at, observed_at=record.observed_at, retrieved_at=record.retrieved_at,
        claims=[EvidenceClaim(statement=c.statement, field=c.field, value=c.value, unit=c.unit) for c in record.claims],
        excerpt=record.excerpt, limitations=record.limitations, supersedes=record.supersedes,
        verification_status=record.verification_status, verified_by=record.verified_by, verified_at=record.verified_at,
        recorded_by=record.recorded_by, recorded_at=record.recorded_at, source=record.source,
    )
