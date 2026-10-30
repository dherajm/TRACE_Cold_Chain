"""Basis of a value from its linked evidence (FR-EVD-06; contracts §9.5).

| Linked evidence (current records only) | Basis |
|---|---|
| none | the value's own basis, unchanged |
| at least one human_verified | verified_evidence |
| only simulated | simulated (P-38, owner-approved) |
| otherwise | unverified_evidence |

A record that another record supersedes no longer counts (P-39, owner-approved);
the dossier references the current record and both stay in the history.
Pass effective records, with verifications applied.
"""

from collections.abc import Iterable, Sequence

from app.evidence.validation import _EvidenceRecord
from app.models.common import Basis, VerificationStatus


def _superseded_ids(records: Iterable[_EvidenceRecord]) -> frozenset[str]:
    return frozenset(record.supersedes for record in records if record.supersedes is not None)


def _compute_basis(own_basis: Basis, linked: Sequence[_EvidenceRecord], superseded_ids: frozenset[str]) -> Basis:
    current = [record for record in linked if record.evidence_id not in superseded_ids]
    if not current:
        return own_basis
    statuses = {record.verification_status for record in current}
    if VerificationStatus.HUMAN_VERIFIED in statuses:
        return Basis.VERIFIED_EVIDENCE
    if statuses == {VerificationStatus.SIMULATED}:
        return Basis.SIMULATED
    return Basis.UNVERIFIED_EVIDENCE
