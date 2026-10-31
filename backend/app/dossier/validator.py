"""Dossier validation (AGENT_CONTRACTS.md §10.5, §10.6; FR-DOS-02 to FR-DOS-04, FR-DOS-10, FR-TRC-04).

`validate_dossier` checks a dossier's JSON form, so a malformed claim (for example
one without a basis) is reported rather than raised:

- sections 1 to 10 in order; an unavailable section gives a reason (`missing_section`);
- the recommendation is the highest-ranked compliant candidate, or null (`invalid_recommendation`);
- every claim has a valid basis, and a derived claim has claim-level supporting
  inputs; a claim with a value has the value's basis, source, and inputs (P-51)
  (`missing_basis`);
- a derived claim references trace entries, and every run output has a trace
  entry (`missing_trace`; the run-trace gaps come from `app.traces.positions`);
- an unknown value carries no value and is shown as "Unknown" (`estimated_unknown`);
- every reference resolves, and the references equal the complete transitive
  closure (D-F), resolved by the injected resolver (`invalid_reference`, `missing_trace`).

Validation failure is never an exception (contracts §10.7). Errors are sorted.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import Field, Strict, ValidationError, model_validator

from app.models.common import Basis, ContractModel, Id
from app.models.compliance import ComplianceResult
from app.models.dossier import ClaimReferences, MaterialClaim
from app.models.provenance import SupportingInput
from app.models.recovery import PlannerResult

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


def _check_claim_references(
    claim: MaterialClaim, required: ClaimReferences | None, resolution_errors: Sequence[str]
) -> list[DossierValidationError]:
    """D-F: a claim's references equal the complete transitive closure of its value and inputs.

    `required` and `resolution_errors` come from `app.traces.closure.resolve_reference_closure`,
    called by the orchestrator (this package does not import `traces`). A required trace that
    is not referenced is `missing_trace`; anything else is `invalid_reference`.
    """

    def error(code: Literal["missing_trace", "invalid_reference"], message: str) -> DossierValidationError:
        return DossierValidationError(code=code, section=claim.section, claim_id=claim.claim_id, message=message)

    if resolution_errors or required is None:
        return [error("invalid_reference", message) for message in resolution_errors] or [
            error("invalid_reference", "reference closure could not be resolved")
        ]
    errors = []
    have, need = set(claim.references.trace_ids), set(required.trace_ids)
    errors += [error("missing_trace", f"trace entry {t!r} is in the closure but not referenced") for t in sorted(need - have)]
    errors += [error("invalid_reference", f"trace entry {t!r} is referenced but not in the closure") for t in sorted(have - need)]
    for field in ("fact_ids", "evidence_ids", "quote_ids"):
        have, need = set(getattr(claim.references, field)), set(getattr(required, field))
        errors += [error("invalid_reference", f"{field}: {i!r} is in the closure but not referenced") for i in sorted(need - have)]
        errors += [error("invalid_reference", f"{field}: {i!r} is referenced but not in the closure") for i in sorted(have - need)]
    return errors


@dataclass(frozen=True)
class KnownReferences:
    """The fact, evidence, and quote IDs that exist for the run, so a claim's references can resolve.

    `derived_fact_ids` are the facts calculated by SEN-DER-01: they are read through their trace
    entries, so a claim whose closure reaches one by its fact ID bypasses its derivation trace.
    """

    fact_ids: frozenset[str]
    evidence_ids: frozenset[str]
    quote_ids: frozenset[str]
    derived_fact_ids: frozenset[str] = frozenset()


Resolver = Callable[[str | None, Sequence[SupportingInput]], tuple[ClaimReferences | None, tuple[str, ...]]]
CLAIM_SECTIONS = (1, 3, 4, 5, 6, 7)
VALID_BASES = {basis.value for basis in Basis}


def _error(code: Any, section: int, claim_id: str | None, message: str) -> DossierValidationError:
    return DossierValidationError(code=code, section=section, claim_id=claim_id, message=message)


def _section_of(output_ref: str) -> int:
    """The section a run output appears in, for a trace-coverage gap (FR-TRC-04)."""
    if output_ref.startswith("/derived_inputs"):
        return 1
    if output_ref.startswith("/analyzer_output/baseline"):
        return 3
    if output_ref.startswith("/compliance_results"):
        return 5
    if output_ref.startswith("/recommended_candidate_id"):
        return 6
    return 4


def _claim_errors(claim: Mapping[str, Any], section: int, resolve: Resolver, known: KnownReferences
                  ) -> list[DossierValidationError]:
    claim_id = claim.get("claim_id") if isinstance(claim.get("claim_id"), str) else None
    basis = claim.get("basis")
    if basis not in VALID_BASES:
        return [_error("missing_basis", section, claim_id, "the claim has no valid basis (FR-DOS-02)")]
    errors = []
    value = claim.get("value")
    inputs = claim.get("supporting_inputs") or []
    references = claim.get("references") or {}
    if claim.get("section") != section or section not in CLAIM_SECTIONS:
        errors.append(_error("invalid_reference", section, claim_id, "material claims belong to their own section, "
                                                                      "and only to sections 1 and 3 to 7"))
    if basis == "derived" and not inputs:
        errors.append(_error("missing_basis", section, claim_id, "a derived claim needs supporting_inputs (FR-API-20)"))
    if basis == "derived" and not references.get("trace_ids"):
        errors.append(_error("missing_trace", section, claim_id, "a derived claim must reference trace entries"))
    if basis == "unknown" and isinstance(value, dict) and value.get("value") is not None:
        errors.append(_error("estimated_unknown", section, claim_id, "an unknown value never carries a value (FR-DOS-03)"))
    if basis == "unknown" and "Unknown" not in str(claim.get("text", "")):
        errors.append(_error("estimated_unknown", section, claim_id, "an unknown value is shown as 'Unknown' (FR-DOS-03)"))
    if isinstance(value, dict) and any(claim.get(f) != value.get(f) for f in ("basis", "source", "supporting_inputs")):
        errors.append(_error("missing_basis", section, claim_id,
                             "a claim with a value has the value's basis, source, and supporting_inputs (P-51)"))
    if errors:
        return errors
    try:
        model = MaterialClaim.model_validate(claim)
    except ValidationError as exc:
        return [_error("invalid_reference", section, claim_id, f"the claim is not well formed: {exc.errors()[0]['msg']}")]
    for field, ids in (("fact_ids", known.fact_ids), ("evidence_ids", known.evidence_ids), ("quote_ids", known.quote_ids)):
        for missing in sorted(set(getattr(model.references, field)) - ids):
            errors.append(_error("invalid_reference", section, claim_id, f"{field}: {missing!r} does not exist"))
    for fact_id in sorted(set(model.references.fact_ids) & known.derived_fact_ids):
        errors.append(_error("missing_trace", section, claim_id,
                             f"derived fact {fact_id!r} is read by its fact ID, not through its SEN-DER-01 trace entry"))
    required, resolution_errors = resolve(model.value.trace_id if model.value else None, model.supporting_inputs)
    return errors + _check_claim_references(model, required, resolution_errors)


def validate_dossier(
    dossier: Any, *, resolve: Resolver, known: KnownReferences, trace_gaps: Sequence[tuple[str, str]],
    recovery: PlannerResult, compliance: Mapping[str, ComplianceResult],
) -> DossierValidation:
    """All contracts §10.6 rules. `trace_gaps` are the run's (output_ref, reason) coverage gaps."""
    data = dossier if isinstance(dossier, Mapping) else dossier.model_dump(mode="json")
    raw_sections = [s for s in data.get("sections", []) if isinstance(s, Mapping)]
    summaries = [_SectionSummary(s.get("number", 0), bool(s.get("available")), s.get("not_available_reason"))
                 for s in raw_sections]
    errors = _check_sections(summaries)
    ranked = [cid for cid in sorted((c for c in recovery.candidates.values() if c.rank is not None),
                                    key=lambda c: c.rank or 0)]
    compliant = {cid for cid, result in compliance.items() if result.compliant}
    recommended = data.get("recommended_candidate_id")
    errors += _check_recommendation(recommended, [c.candidate_id for c in ranked], compliant)
    section_6 = next((s for s in raw_sections if s.get("number") == RECOMMENDATION_SECTION), None)
    if section_6 is not None and section_6.get("content", {}).get("recommended_candidate_id") != recommended:
        errors.append(_recommendation_error("section 6 names a different recommendation than the dossier"))
    for section in raw_sections:
        for claim in section.get("claims", []):
            errors += _claim_errors(claim, int(section.get("number", 0)), resolve, known)
    for output_ref, reason in trace_gaps:
        errors.append(_error("missing_trace", _section_of(output_ref), None, f"{output_ref}: {reason} (FR-TRC-04)"))
    errors.sort(key=lambda e: (e.section, e.claim_id or "", e.code, e.message))
    return DossierValidation(valid=not errors, errors=errors)
