"""Evidence Manager (spec §7.4; FR-EVD-01 to FR-EVD-08; contracts §9; EC-EVD-01 to EC-EVD-04, EC-EVD-06, EC-EVD-07)."""

from dataclasses import replace
from typing import Any

import pytest

from app.evidence.basis import _compute_basis, _superseded_ids
from app.evidence.validation import (
    EVIDENCE_SIMULATED_NOT_VERIFIABLE,
    EXCERPT_MAX_CHARS,
    FIELD_INVALID,
    UNKNOWN_EVIDENCE,
    _effective,
    _EvidenceRecord,
    _validate_links,
    _validate_new,
    _validate_verification,
    _VerificationEvent,
)
from app.models.common import Basis, Source, VerificationStatus
from app.models.errors import ContractError

NOW = "2026-10-31T09:00:00+00:00"


def raw(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "source_type": "carrier_advisory",
        "source_reference": "Carrier advisory 12",
        "locator": None,
        "locator_unavailable_reason": "printed notice",
        "claims": [{"statement": "Segment closed for 14 days", "field": "duration_days", "value": 14, "unit": "days"}],
        "limitations": "single source",
    }
    for key, value in changes.items():
        if value is ...:
            values.pop(key, None)
        else:
            values[key] = value
    return values


def new(data: Any = None, origin: str = "client", existing: tuple[str, ...] = ()) -> _EvidenceRecord | list[ContractError]:
    return _validate_new(raw() if data is None else data, origin=origin, evidence_id="EV-1", actor_id="user-1",  # type: ignore[arg-type]
                         now=NOW, existing_ids=existing)


def record(data: Any = None, origin: str = "client", existing: tuple[str, ...] = ()) -> _EvidenceRecord:
    result = new(data, origin, existing)
    assert isinstance(result, _EvidenceRecord), result
    return result


def fields_of(result: Any) -> set[str | None]:
    assert isinstance(result, list), result
    return {error.field for error in result}


def test_client_record_gets_server_fields() -> None:
    r = record()
    assert (r.evidence_id, r.recorded_by, r.recorded_at) == ("EV-1", "user-1", NOW)
    assert (r.verification_status, r.source) == (VerificationStatus.UNVERIFIED, Source.USER_INPUT)
    assert (r.verified_by, r.verified_at) == (None, None)
    assert r.claims[0].value == 14


def test_adapter_record_is_simulated() -> None:
    r = record(raw(source_type="simulated_fixture"), origin="adapter")
    assert (r.verification_status, r.source) == (VerificationStatus.SIMULATED, Source.SIMULATED)


def test_ec_evd_01_missing_or_empty_limitations_is_rejected() -> None:
    assert "limitations" in fields_of(new(raw(limitations=...)))
    assert "limitations" in fields_of(new(raw(limitations="  ")))


def test_ec_evd_02_no_locator_with_a_reason_is_accepted() -> None:
    r = record()
    assert (r.locator, r.locator_unavailable_reason) == (None, "printed notice")


def test_missing_locator_without_a_reason_is_rejected() -> None:
    assert "locator_unavailable_reason" in fields_of(new(raw(locator_unavailable_reason=...)))


def test_ec_evd_03_unknown_times_stay_null_and_are_never_defaulted() -> None:
    r = record(raw(locator="DOC-7", retrieved_at=NOW))
    assert (r.published_at, r.observed_at, r.retrieved_at) == (None, None, NOW)


def test_p34_web_source_needs_retrieved_at() -> None:
    assert "retrieved_at" in fields_of(new(raw(locator="https://example.org/notice")))
    assert record(raw(locator="https://example.org/notice", retrieved_at=NOW)).retrieved_at == NOW
    assert record(raw(locator="DOC-7")).retrieved_at is None  # not a web source


@pytest.mark.parametrize("field", ["published_at", "observed_at", "retrieved_at"])
def test_timestamps_must_be_utc(field: str) -> None:
    assert field in fields_of(new(raw(**{field: "2026-10-31T09:00:00"})))
    assert field in fields_of(new(raw(**{field: "yesterday"})))


@pytest.mark.parametrize("claims", [..., [], "text", [{"statement": ""}], [{"field": "x"}], [{"statement": "s", "extra": 1}],
                                    [{"statement": "s", "value": 1.5}]])
def test_claims_are_required_and_well_formed(claims: Any) -> None:
    assert any(f and f.startswith("claims") for f in fields_of(new(raw(claims=claims))))


@pytest.mark.parametrize("field", sorted(["evidence_id", "verification_status", "verified_by", "verified_at", "recorded_by", "recorded_at", "source"]))
def test_p47_server_generated_fields_are_rejected(field: str) -> None:
    assert field in fields_of(new(raw(**{field: "x"})))


def test_unknown_fields_are_rejected() -> None:
    assert "colour" in fields_of(new(raw(colour="red")))


@pytest.mark.parametrize("source_type", ["simulated_fixture", "sap_system", "rumour"])
def test_p48_client_source_type_restrictions(source_type: str) -> None:
    assert "source_type" in fields_of(new(raw(source_type=source_type)))


def test_excerpt_length_limit() -> None:
    assert record(raw(excerpt="x" * EXCERPT_MAX_CHARS)).excerpt
    assert "excerpt" in fields_of(new(raw(excerpt="x" * (EXCERPT_MAX_CHARS + 1))))


def test_supersedes_must_reference_an_existing_record() -> None:
    assert "supersedes" in fields_of(new(raw(supersedes="EV-0")))
    assert record(raw(supersedes="EV-0"), existing=("EV-0",)).supersedes == "EV-0"


def test_not_a_json_object() -> None:
    assert fields_of(new([1, 2])) == {None}


def test_every_error_is_field_invalid() -> None:
    result = new(raw(limitations=..., claims=[]))
    assert isinstance(result, list) and {e.code for e in result} == {FIELD_INVALID}


# --- Verification (FR-EVD-04, EC-EVD-07) ----------------------------------------------------


def test_verification_event_and_effective_status() -> None:
    r = record()
    event = _validate_verification(r, actor_id="user-2", now=NOW)
    assert event == _VerificationEvent("EV-1", "user-2", NOW)
    effective = _effective(r, [event])
    assert (effective.verification_status, effective.verified_by, effective.verified_at) == (
        VerificationStatus.HUMAN_VERIFIED, "user-2", NOW,
    )
    assert r.verification_status == VerificationStatus.UNVERIFIED  # the record itself never changes


def test_earliest_verification_counts() -> None:
    r = record()
    later = _VerificationEvent("EV-1", "user-3", "2026-10-31T10:00:00+00:00")
    earlier = _VerificationEvent("EV-1", "user-2", NOW)
    assert _effective(r, [later, earlier]).verified_by == "user-2"
    assert _effective(r, [_VerificationEvent("EV-OTHER", "user-2", NOW)]) == r


def test_ec_evd_07_simulated_evidence_cannot_be_verified() -> None:
    r = record(raw(source_type="simulated_fixture"), origin="adapter")
    result = _validate_verification(r, actor_id="user-2", now=NOW)
    assert isinstance(result, ContractError) and result.code == EVIDENCE_SIMULATED_NOT_VERIFIABLE
    assert _effective(r, [_VerificationEvent("EV-1", "user-2", NOW)]).verification_status == VerificationStatus.SIMULATED


# --- Links (FR-EVD-06, EC-EVD-04) --------------------------------------------------------------


def test_ec_evd_04_links_to_unknown_evidence_are_rejected() -> None:
    assert _validate_links(["EV-1"], {"EV-1"}) == []
    errors = _validate_links(["EV-1", "EV-9", 5], {"EV-1"})
    assert [(e.code, e.field) for e in errors] == [(UNKNOWN_EVIDENCE, "evidence_ids.1"), (UNKNOWN_EVIDENCE, "evidence_ids.2")]


# --- Basis (FR-EVD-06, P-38, P-39, EC-EVD-06) -----------------------------------------------------


def status(r: _EvidenceRecord, verification_status: VerificationStatus, evidence_id: str = "EV-1") -> _EvidenceRecord:
    return replace(r, verification_status=verification_status, evidence_id=evidence_id)


def test_basis_without_evidence_is_unchanged() -> None:
    assert _compute_basis(Basis.USER_PROVIDED, [], frozenset()) == Basis.USER_PROVIDED


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([VerificationStatus.HUMAN_VERIFIED], Basis.VERIFIED_EVIDENCE),
        ([VerificationStatus.HUMAN_VERIFIED, VerificationStatus.UNVERIFIED], Basis.VERIFIED_EVIDENCE),
        ([VerificationStatus.UNVERIFIED], Basis.UNVERIFIED_EVIDENCE),
        ([VerificationStatus.SIMULATED], Basis.SIMULATED),
        ([VerificationStatus.SIMULATED, VerificationStatus.UNVERIFIED], Basis.UNVERIFIED_EVIDENCE),
    ],
)
def test_basis_from_linked_evidence(statuses: list[VerificationStatus], expected: Basis) -> None:
    linked = [status(record(), s, f"EV-{i}") for i, s in enumerate(statuses)]
    assert _compute_basis(Basis.USER_PROVIDED, linked, frozenset()) == expected


def test_ec_evd_06_superseded_records_do_not_count() -> None:
    old = status(record(), VerificationStatus.HUMAN_VERIFIED, "EV-0")
    correction = replace(status(record(), VerificationStatus.UNVERIFIED, "EV-1"), supersedes="EV-0")
    superseded = _superseded_ids([old, correction])
    assert superseded == frozenset({"EV-0"})
    assert _compute_basis(Basis.USER_PROVIDED, [old, correction], superseded) == Basis.UNVERIFIED_EVIDENCE
    assert _compute_basis(Basis.USER_PROVIDED, [old], superseded) == Basis.USER_PROVIDED
