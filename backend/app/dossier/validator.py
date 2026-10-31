"""Dossier validation (AGENT_CONTRACTS.md §10.5, §10.6; FR-DOS-02 to FR-DOS-04, FR-DOS-10).

`DossierValidation` and its error entries carry no `source` field, so they are
final contract models. Two checks are implemented: sections (`missing_section`,
FR-DOS-10) and the recommendation (`invalid_recommendation`, FR-DOS-04), both
owner-approved codes. The claim-level checks (`missing_basis`,
`invalid_reference`, `missing_trace`, `estimated_unknown`) need `MaterialClaim`,
which waits on C-10 and P-51. Trace coverage lives in `app.traces.builder`; the
orchestrator maps its gaps to `missing_trace`.

Validation failure is never an exception (contracts §10.7).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import Field, Strict, model_validator

from app.models.common import ContractModel, Id

SECTION_NUMBERS = tuple(range(1, 11))  # spec §7.7: ten ordered sections
RECOMMENDATION_SECTION = 6  # spec §7.7: recommendation and rationale


class DossierValidationError(ContractModel):
    code: Literal[
        "missing_basis",
        "invalid_reference",
        "missing_trace",
        "estimated_unknown",
        "missing_section",
        "invalid_recommendation",
    ]
    section: Annotated[int, Strict(), Field(ge=1, le=10)]
    claim_id: Id | None
    message: str

    @model_validator(mode="after")
    def _section_level_errors_have_no_claim(self) -> Self:
        if self.code in ("missing_section", "invalid_recommendation") and self.claim_id is not None:
            raise ValueError(f"{self.code} is a section-level error; claim_id must be null")
        return self


class DossierValidation(ContractModel):
    valid: bool
    errors: list[DossierValidationError]

    @model_validator(mode="after")
    def _valid_iff_no_errors(self) -> Self:
        if self.valid == bool(self.errors):
            raise ValueError("valid must be true exactly when there are no errors")
        return self


@dataclass(frozen=True)
class _SectionSummary:
    number: int
    available: bool
    not_available_reason: str | None


def _section_error(section: int, message: str) -> DossierValidationError:
    return DossierValidationError(code="missing_section", section=section, claim_id=None, message=message)


def _check_sections(sections: Sequence[_SectionSummary]) -> list[DossierValidationError]:
    """FR-DOS-10, spec §7.7: sections 1-10 in order; an unavailable section gives a reason.

    Each faulty position is reported against the section number expected there;
    sections beyond ten are reported against section 10.
    """
    errors = []
    for position, expected in enumerate(SECTION_NUMBERS):
        if position >= len(sections):
            errors.append(_section_error(expected, f"section {expected} is missing"))
            continue
        section = sections[position]
        if section.number != expected:
            errors.append(_section_error(expected, f"expected section {expected} here, found section {section.number}"))
        elif not section.available and not (section.not_available_reason or "").strip():
            errors.append(_section_error(expected, f"section {expected} is unavailable without a reason"))
    if len(sections) > len(SECTION_NUMBERS):
        extra = [section.number for section in sections[len(SECTION_NUMBERS):]]
        errors.append(_section_error(SECTION_NUMBERS[-1], f"unexpected sections after section 10: {extra}"))
    return errors


def _expected_recommendation(ranked_candidate_ids: Sequence[str], compliant_ids: Collection[str]) -> str | None:
    """CLAUDE.md §5: the highest-ranked compliant candidate, or None if none is compliant."""
    return next((candidate for candidate in ranked_candidate_ids if candidate in compliant_ids), None)


def _recommendation_error(message: str) -> DossierValidationError:
    return DossierValidationError(
        code="invalid_recommendation", section=RECOMMENDATION_SECTION, claim_id=None, message=message
    )


def _check_recommendation(
    recommended_candidate_id: str | None, ranked_candidate_ids: Sequence[str], compliant_ids: Collection[str]
) -> list[DossierValidationError]:
    """FR-DOS-04. `ranked_candidate_ids` is in rank order and excludes unranked candidates (unknown arrival)."""
    if len(set(ranked_candidate_ids)) != len(ranked_candidate_ids):
        return [_recommendation_error("ranked candidate IDs must be unique")]
    expected = _expected_recommendation(ranked_candidate_ids, compliant_ids)
    if recommended_candidate_id != expected:
        return [
            _recommendation_error(
                f"recommended {recommended_candidate_id!r}, but the highest-ranked compliant candidate is {expected!r}"
            )
        ]
    return []


def validate_dossier_structure(
    sections: Sequence[_SectionSummary],
    recommended_candidate_id: str | None,
    ranked_candidate_ids: Sequence[str],
    compliant_ids: Collection[str],
) -> DossierValidation:
    """Run the section and recommendation checks; claim-level checks are added with `MaterialClaim`."""
    errors = _check_sections(sections) + _check_recommendation(
        recommended_candidate_id, ranked_candidate_ids, compliant_ids
    )
    return DossierValidation(valid=not errors, errors=errors)
