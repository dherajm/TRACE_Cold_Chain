"""Dossier validation (AGENT_CONTRACTS.md §10.5, §10.6; FR-DOS-02 to FR-DOS-04, FR-DOS-10).

`DossierValidation` and its error entries carry no `source` field, so they are
final contract models. The claim-level checks that fill them (missing basis,
unresolved references, missing trace, estimated unknown) need `MaterialClaim`,
which waits on C-10 and P-51.

The two checks implemented here have no error code in the §10.5 vocabulary,
so they return private findings tagged with their requirement ID instead of
invented codes. Validation failure is never an exception (contracts §10.7).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import Field, Strict, model_validator

from app.models.common import ContractModel, Id

SECTION_NUMBERS = tuple(range(1, 11))  # spec §7.7: ten ordered sections


class DossierValidationError(ContractModel):
    code: Literal["missing_basis", "invalid_reference", "missing_trace", "estimated_unknown"]
    section: Annotated[int, Strict(), Field(ge=1, le=10)]
    claim_id: Id | None
    message: str


class DossierValidation(ContractModel):
    valid: bool
    errors: list[DossierValidationError]

    @model_validator(mode="after")
    def _valid_iff_no_errors(self) -> Self:
        if self.valid == bool(self.errors):
            raise ValueError("valid must be true exactly when there are no errors")
        return self


@dataclass(frozen=True)
class _Finding:
    requirement: str  # e.g. "FR-DOS-10"; no §10.5 code exists for these checks
    subject: str
    message: str


@dataclass(frozen=True)
class _SectionSummary:
    number: int
    available: bool
    not_available_reason: str | None


def _check_sections(sections: Sequence[_SectionSummary]) -> list[_Finding]:
    """FR-DOS-10, spec §7.7: all ten sections, in order; an unavailable section gives a reason."""
    findings = []
    numbers = tuple(section.number for section in sections)
    if numbers != SECTION_NUMBERS:
        findings.append(_Finding("FR-DOS-10", "sections", f"expected sections 1-10 in order, got {list(numbers)}"))
    for section in sections:
        if not section.available and not (section.not_available_reason or "").strip():
            findings.append(
                _Finding("FR-DOS-10", f"section {section.number}", "an unavailable section must give a reason")
            )
    return findings


def _expected_recommendation(ranked_candidate_ids: Sequence[str], compliant_ids: Collection[str]) -> str | None:
    """CLAUDE.md §5: the highest-ranked compliant candidate, or None if none is compliant."""
    return next((candidate for candidate in ranked_candidate_ids if candidate in compliant_ids), None)


def _check_recommendation(
    recommended_candidate_id: str | None, ranked_candidate_ids: Sequence[str], compliant_ids: Collection[str]
) -> list[_Finding]:
    """FR-DOS-04. `ranked_candidate_ids` is in rank order and excludes unranked candidates (unknown arrival)."""
    if len(set(ranked_candidate_ids)) != len(ranked_candidate_ids):
        return [_Finding("FR-DOS-04", "ranking", "ranked candidate IDs must be unique")]
    expected = _expected_recommendation(ranked_candidate_ids, compliant_ids)
    if recommended_candidate_id != expected:
        return [
            _Finding(
                "FR-DOS-04",
                "recommendation",
                f"recommended {recommended_candidate_id!r}, but the highest-ranked compliant candidate is {expected!r}",
            )
        ]
    return []
