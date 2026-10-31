"""Evidence Manager contract boundary: `_EvidenceRecord` -> `EvidenceRecord` (AGENT_CONTRACTS.md §9.3; CLAUDE.md §8.2)."""

from dataclasses import fields
from typing import Any

import pytest
from pydantic import ValidationError

from app.evidence.boundary import to_evidence_record
from app.evidence.validation import _effective, _validate_verification, _VerificationEvent
from app.models.common import Source, VerificationStatus
from app.models.evidence import EvidenceRecord
from tests.unit.evidence.test_evidence import NOW, raw, record


def test_client_record_converts_as_user_input() -> None:
    r = record()
    converted = to_evidence_record(r)
    assert (converted.source, converted.verification_status) == (Source.USER_INPUT, VerificationStatus.UNVERIFIED)
    assert converted.model_dump(mode="json")["claims"] == [
        {"statement": "Segment closed for 14 days", "field": "duration_days", "value": 14, "unit": "day"}
    ]


def test_every_field_is_copied() -> None:
    r = record()
    dumped = to_evidence_record(r).model_dump(mode="json")
    for f in fields(r):
        if f.name != "claims":
            original = getattr(r, f.name)
            assert dumped[f.name] == (original.value if hasattr(original, "value") else original), f.name


def test_adapter_fixture_stays_simulated() -> None:
    converted = to_evidence_record(record(raw(source_type="simulated_fixture"), origin="adapter"))
    assert (converted.source, converted.verification_status) == (Source.SIMULATED, VerificationStatus.SIMULATED)


def test_human_verified_record_converts_with_its_stamps() -> None:
    r = record()
    event = _validate_verification(r, actor_id="user-2", now=NOW)
    assert isinstance(event, _VerificationEvent)
    converted = to_evidence_record(_effective(r, [event]))
    assert (converted.verification_status, converted.verified_by, converted.verified_at) == (
        VerificationStatus.HUMAN_VERIFIED, "user-2", NOW,
    )
    assert converted.source == Source.USER_INPUT


def test_unknown_times_stay_null() -> None:
    converted = to_evidence_record(record())
    assert (converted.published_at, converted.observed_at, converted.retrieved_at) == (None, None, None)


# --- The EvidenceRecord model rejects what the established rules forbid -----------------------


def base() -> dict[str, Any]:
    return to_evidence_record(record()).model_dump()


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "trace_workflow"},
        {"source": "sap_hana_cloud"},
        {"source": "simulated"},  # simulated source with a non-simulated status
        {"verification_status": "simulated"},  # simulated status on user evidence
        {"verification_status": "human_verified"},  # no verifier stamps
        {"verified_by": "user-2", "verified_at": NOW},  # stamps without verification
        {"locator": None, "locator_unavailable_reason": "  "},
        {"limitations": " "},
        {"claims": []},
        {"published_at": "2026-10-31T09:00:00"},  # not UTC
        {"unexpected": 1},
    ],
)
def test_invalid_records_are_rejected(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        EvidenceRecord.model_validate({**base(), **changes})


def test_simulated_evidence_cannot_be_human_verified() -> None:
    sim = to_evidence_record(record(raw(source_type="simulated_fixture"), origin="adapter")).model_dump()
    with pytest.raises(ValidationError):
        EvidenceRecord.model_validate({**sim, "verification_status": "human_verified", "verified_by": "user-2", "verified_at": NOW})


def test_record_is_frozen_and_round_trips() -> None:
    converted = to_evidence_record(record())
    assert EvidenceRecord.model_validate_json(converted.model_dump_json()) == converted
    with pytest.raises(ValidationError):
        converted.source = Source.SIMULATED  # type: ignore[misc]
