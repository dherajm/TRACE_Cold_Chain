"""Evidence Manager: validating new records, verifications, and links (spec §7.4; FR-EVD-01 to FR-EVD-08; contracts §9).

Pure: no I/O, clock reads, or randomness. The orchestrator injects `now`, the
actor, and the new record's ID, and persists what this module returns. Evidence
is never generated here (FR-EVD-08): records come only from client input or the
simulated adapter.

Owner-approved decisions applied:
- P-47: a client request that sets a server-generated field is rejected (422).
- P-48: a client may not submit `simulated_fixture` evidence.
- P-34: a web source is one whose locator is an http(s) URL; it needs `retrieved_at`.
- P-37: verifying simulated evidence is refused (422).
- P-35 (Technical Design default): excerpts are at most 500 characters.

Records are immutable; verification is a separate event (P-36, stored by the
orchestrator in M9), and the effective status combines the two.

Only the kernel is implemented. Records are private structures for consistency
with the other M2–M6 kernels; their `source` values are the established ones
(contracts §1.6 item 5).
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from pydantic import TypeAdapter, ValidationError

from app.models.common import EvidenceSourceType, Source, UtcTimestamp, VerificationStatus
from app.models.errors import ContractError

FIELD_INVALID = "FIELD_INVALID"
UNKNOWN_EVIDENCE = "UNKNOWN_EVIDENCE"
EVIDENCE_SIMULATED_NOT_VERIFIABLE = "EVIDENCE_SIMULATED_NOT_VERIFIABLE"

EXCERPT_MAX_CHARS = 500  # P-35, Technical Design default

Origin = Literal["client", "adapter"]

CLIENT_FIELDS = frozenset({
    "source_type", "source_reference", "locator", "locator_unavailable_reason", "published_at", "observed_at",
    "retrieved_at", "claims", "excerpt", "limitations", "supersedes",
})
SERVER_FIELDS = frozenset({
    "evidence_id", "verification_status", "verified_by", "verified_at", "recorded_by", "recorded_at", "source",
})
_CLAIM_FIELDS = frozenset({"statement", "field", "value", "unit"})
_TIMESTAMP = TypeAdapter(UtcTimestamp)


@dataclass(frozen=True)
class _Claim:
    statement: str
    field: str | None
    value: Any  # JSON without floats
    unit: str | None


@dataclass(frozen=True)
class _EvidenceRecord:
    evidence_id: str
    source_type: EvidenceSourceType
    source_reference: str
    locator: str | None
    locator_unavailable_reason: str | None
    published_at: str | None  # never defaulted (EC-EVD-03)
    observed_at: str | None
    retrieved_at: str | None
    claims: tuple[_Claim, ...]
    excerpt: str | None
    limitations: str
    supersedes: str | None
    verification_status: VerificationStatus
    verified_by: str | None
    verified_at: str | None
    recorded_by: str
    recorded_at: str
    source: Source


@dataclass(frozen=True)
class _VerificationEvent:
    evidence_id: str
    verified_by: str
    verified_at: str


def _error(field: str | None, message: str, code: str = FIELD_INVALID) -> ContractError:
    return ContractError(code=code, field=field, message=message)


def _non_empty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _optional_str(value: object) -> bool:
    return value is None or isinstance(value, str)


def _is_json_without_floats(value: object) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, list):
        return all(_is_json_without_floats(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_without_floats(item) for key, item in value.items())
    return False


def _is_web_locator(locator: str | None) -> bool:
    """P-34: a web source is one whose locator is an http(s) URL."""
    return locator is not None and locator.strip().lower().startswith(("http://", "https://"))


def _check_claims(raw: object, errors: list[ContractError]) -> tuple[_Claim, ...]:
    if not isinstance(raw, list) or not raw:
        errors.append(_error("claims", "at least one claim is required"))
        return ()
    claims = []
    for index, claim in enumerate(raw):
        where = f"claims.{index}"
        if not isinstance(claim, Mapping) or not set(claim) <= _CLAIM_FIELDS or "statement" not in claim:
            errors.append(_error(where, "a claim has a statement and optional field, value, and unit"))
            continue
        if not _non_empty_str(claim["statement"]):
            errors.append(_error(f"{where}.statement", "a claim statement must be non-empty text"))
        if not (_optional_str(claim.get("field")) and _optional_str(claim.get("unit"))):
            errors.append(_error(where, "a claim's field and unit must be text"))
        if not _is_json_without_floats(claim.get("value")):
            errors.append(_error(f"{where}.value", "a claim value must be JSON without floating-point numbers"))
        claims.append(_Claim(claim["statement"], claim.get("field"), claim.get("value"), claim.get("unit")))
    return tuple(claims)


def _validate_new(
    raw: object,
    *,
    origin: Origin,
    evidence_id: str,
    actor_id: str,
    now: str,
    existing_ids: Collection[str],
) -> _EvidenceRecord | list[ContractError]:
    """Validate a new evidence record (FR-EVD-01, FR-EVD-02) and set its server-generated fields."""
    if not isinstance(raw, Mapping):
        return [_error(None, "evidence must be a JSON object")]
    errors: list[ContractError] = []
    errors += [_error(name, "server-generated field; a client cannot set it") for name in sorted(SERVER_FIELDS & set(raw))]
    errors += [_error(name, "unknown evidence field") for name in sorted(set(raw) - CLIENT_FIELDS - SERVER_FIELDS)]

    source_type = raw.get("source_type")
    if source_type not in EvidenceSourceType.__members__.values():
        errors.append(_error("source_type", "unknown evidence source type"))
    elif source_type == EvidenceSourceType.SAP_SYSTEM:
        errors.append(_error("source_type", "sap_system evidence is future-only"))
    elif source_type == EvidenceSourceType.SIMULATED_FIXTURE and origin == "client":
        errors.append(_error("source_type", "a client cannot submit simulated_fixture evidence"))  # P-48

    if not _non_empty_str(raw.get("source_reference")):
        errors.append(_error("source_reference", "source_reference must be non-empty text"))
    if not _non_empty_str(raw.get("limitations")):
        errors.append(_error("limitations", "limitations must be non-empty text"))  # EC-EVD-01

    locator = raw.get("locator")
    if not _optional_str(locator) or (isinstance(locator, str) and not locator.strip()):
        errors.append(_error("locator", "locator must be non-empty text or null"))
    elif locator is None and not _non_empty_str(raw.get("locator_unavailable_reason")):
        errors.append(_error("locator_unavailable_reason", "a missing locator needs a reason"))  # FR-EVD-02
    elif not _optional_str(raw.get("locator_unavailable_reason")):
        errors.append(_error("locator_unavailable_reason", "locator_unavailable_reason must be text or null"))

    times: dict[str, str | None] = {}
    for name in ("published_at", "observed_at", "retrieved_at"):
        value = raw.get(name)
        if value is None:
            times[name] = None  # unknown times stay null (EC-EVD-03)
            continue
        try:
            times[name] = _TIMESTAMP.validate_python(value)
        except ValidationError:
            errors.append(_error(name, "must be an ISO 8601 UTC timestamp or null"))
    if isinstance(locator, str) and _is_web_locator(locator) and raw.get("retrieved_at") is None:
        errors.append(_error("retrieved_at", "a web source needs retrieved_at"))  # P-34

    claims = _check_claims(raw.get("claims"), errors)

    excerpt = raw.get("excerpt")
    if not _optional_str(excerpt) or (isinstance(excerpt, str) and len(excerpt) > EXCERPT_MAX_CHARS):
        errors.append(_error("excerpt", f"excerpt must be text of at most {EXCERPT_MAX_CHARS} characters"))

    supersedes = raw.get("supersedes")
    if supersedes is not None and (not isinstance(supersedes, str) or supersedes not in existing_ids):
        errors.append(_error("supersedes", "supersedes must reference an existing evidence record"))

    if errors:
        return errors
    return _EvidenceRecord(
        evidence_id=evidence_id,
        source_type=EvidenceSourceType(source_type),
        source_reference=raw["source_reference"],
        locator=locator,
        locator_unavailable_reason=raw.get("locator_unavailable_reason"),
        published_at=times["published_at"],
        observed_at=times["observed_at"],
        retrieved_at=times["retrieved_at"],
        claims=claims,
        excerpt=excerpt,
        limitations=raw["limitations"],
        supersedes=supersedes,
        verification_status=VerificationStatus.SIMULATED if origin == "adapter" else VerificationStatus.UNVERIFIED,
        verified_by=None,
        verified_at=None,
        recorded_by=actor_id,
        recorded_at=now,
        source=Source.SIMULATED if origin == "adapter" else Source.USER_INPUT,
    )


def _validate_verification(record: _EvidenceRecord, *, actor_id: str, now: str) -> _VerificationEvent | ContractError:
    """FR-EVD-04: a user may mark a record human_verified; simulated evidence never (EC-EVD-07).

    FR-EVD-05 (verifier differs from recorder) is Should and is not enforced.
    """
    if record.verification_status == VerificationStatus.SIMULATED:
        return _error("evidence_id", "simulated evidence can never be marked human_verified", EVIDENCE_SIMULATED_NOT_VERIFIABLE)
    return _VerificationEvent(record.evidence_id, actor_id, now)


def _effective(record: _EvidenceRecord, events: Sequence[_VerificationEvent]) -> _EvidenceRecord:
    """The record with its verification applied; the earliest event counts. The stored record never changes."""
    own = sorted((e for e in events if e.evidence_id == record.evidence_id), key=lambda e: e.verified_at)
    if not own or record.verification_status == VerificationStatus.SIMULATED:
        return record
    return replace(record, verification_status=VerificationStatus.HUMAN_VERIFIED,
                   verified_by=own[0].verified_by, verified_at=own[0].verified_at)


def _validate_links(evidence_ids: Sequence[object], known_ids: Collection[str], field: str = "evidence_ids") -> list[ContractError]:
    """FR-EVD-06: links to unknown evidence IDs are rejected (EC-EVD-04)."""
    return [
        _error(f"{field}.{index}", f"unknown evidence ID {evidence_id}", UNKNOWN_EVIDENCE)
        for index, evidence_id in enumerate(evidence_ids)
        if not isinstance(evidence_id, str) or evidence_id not in known_ids
    ]
