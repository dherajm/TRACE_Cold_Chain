"""Dossier validation models and checks (AGENT_CONTRACTS.md §10.5, §10.6; FR-DOS-04, FR-DOS-10)."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.dossier.validator import (
    DossierValidation,
    DossierValidationError,
    _check_recommendation,
    _check_sections,
    _SectionSummary,
)


def error(**overrides: Any) -> dict[str, Any]:
    return {"code": "missing_basis", "section": 3, "claim_id": "clm-1", "message": "no basis", **overrides}


# --- DossierValidation (§10.5) ---------------------------------------------------


@pytest.mark.parametrize("code", ["missing_basis", "invalid_reference", "missing_trace", "estimated_unknown"])
def test_documented_error_codes_are_accepted(code: str) -> None:
    assert DossierValidationError.model_validate(error(code=code)).code == code


@pytest.mark.parametrize("code", ["section_missing", "recommendation_mismatch", ""])
def test_undocumented_error_codes_are_rejected(code: str) -> None:
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(error(code=code))


@pytest.mark.parametrize("section", [0, 11, True, "3"])
def test_section_must_be_1_to_10(section: Any) -> None:
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(error(section=section))


def test_claim_id_is_required_but_nullable() -> None:
    assert DossierValidationError.model_validate(error(claim_id=None)).claim_id is None
    data = error()
    del data["claim_id"]
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(data)


def test_valid_means_no_errors() -> None:
    assert DossierValidation(valid=True, errors=[]).valid is True
    invalid = DossierValidation.model_validate({"valid": False, "errors": [error()]})
    assert invalid.model_dump(mode="json") == {"valid": False, "errors": [error()]}
    with pytest.raises(ValidationError):
        DossierValidation(valid=True, errors=[DossierValidationError.model_validate(error())])
    with pytest.raises(ValidationError):
        DossierValidation(valid=False, errors=[])


def test_models_reject_extra_fields_and_are_frozen() -> None:
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(error(severity="high"))
    result = DossierValidation(valid=True, errors=[])
    with pytest.raises(ValidationError):
        result.valid = False


# --- FR-DOS-10: ten sections; unavailable sections give a reason -----------------


def sections(**unavailable: str | None) -> list[_SectionSummary]:
    return [
        _SectionSummary(n, f"s{n}" not in unavailable, unavailable.get(f"s{n}"))
        for n in range(1, 11)
    ]


def test_all_ten_sections_pass() -> None:
    assert _check_sections(sections(s4="Not available: no route plan in this scenario")) == []


def test_missing_or_reordered_sections_fail() -> None:
    assert [f.requirement for f in _check_sections(sections()[:9])] == ["FR-DOS-10"]
    swapped = sections()
    swapped[2], swapped[3] = swapped[3], swapped[2]
    assert _check_sections(swapped)[0].subject == "sections"


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_unavailable_section_without_a_reason_fails(reason: str | None) -> None:
    findings = _check_sections(sections(s7=reason))
    assert [(f.requirement, f.subject) for f in findings] == [("FR-DOS-10", "section 7")]


# --- FR-DOS-04: recommendation = highest-ranked compliant candidate, or null ----

TF1_RANKED = ["ALT-AIR", "ALT-SEAAIR", "ALT-RAIL", "ALT-CAPE", "ALT-SUEZ"]  # CLAUDE.md §9.3
INSULIN_RANKED = ["OPT-B", "OPT-A", "OPT-C"]  # CLAUDE.md §9.1


def test_tf1_v1_recommendation_is_air() -> None:
    assert _check_recommendation("ALT-AIR", TF1_RANKED, set(TF1_RANKED)) == []
    assert _check_recommendation("ALT-SEAAIR", TF1_RANKED, set(TF1_RANKED))[0].requirement == "FR-DOS-04"


def test_insulin_recommendation_skips_the_non_compliant_top_rank() -> None:
    assert _check_recommendation("OPT-A", INSULIN_RANKED, {"OPT-A", "OPT-C"}) == []
    assert _check_recommendation("OPT-B", INSULIN_RANKED, {"OPT-A", "OPT-C"}) != []


def test_recommendation_is_null_when_nothing_is_compliant() -> None:
    assert _check_recommendation(None, INSULIN_RANKED, set()) == []
    assert _check_recommendation("OPT-A", INSULIN_RANKED, set()) != []
    assert _check_recommendation(None, INSULIN_RANKED, {"OPT-C"}) != []


def test_compliant_but_unranked_candidates_are_never_recommended() -> None:
    # Unranked candidates (unknown arrival) are not in the ranked list.
    assert _check_recommendation(None, ["ALT-A"], {"ALT-X"}) == []
    assert _check_recommendation("ALT-X", ["ALT-A"], {"ALT-X"}) != []


def test_duplicate_ranked_ids_fail() -> None:
    assert _check_recommendation("A", ["A", "A"], {"A"})[0].subject == "ranking"
