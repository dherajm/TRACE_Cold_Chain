"""Dossier validation models and checks (AGENT_CONTRACTS.md §10.5, §10.6; FR-DOS-04, FR-DOS-10)."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.dossier.validator import (
    DossierValidation,
    DossierValidationError,
    _check_claim_references,
    _check_recommendation,
    _check_sections,
    _SectionSummary,
    validate_dossier_structure,
)
from app.models.dossier import ClaimReferences, MaterialClaim
from app.models.traces import trace_id_for

ALL_CODES = [
    "missing_basis",
    "invalid_reference",
    "missing_trace",
    "estimated_unknown",
    "missing_section",
    "invalid_recommendation",
]
SECTION_LEVEL = {"missing_section", "invalid_recommendation"}


def error(**overrides: Any) -> dict[str, Any]:
    return {"code": "missing_basis", "section": 3, "claim_id": "clm-1", "message": "no basis", **overrides}


def section_error(code: str, **overrides: Any) -> dict[str, Any]:
    return error(code=code, claim_id=None if code in SECTION_LEVEL else "clm-1", **overrides)


# --- DossierValidation (§10.5) ---------------------------------------------------


@pytest.mark.parametrize("code", ALL_CODES)
def test_each_of_the_six_codes_is_represented(code: str) -> None:
    entry = DossierValidationError.model_validate(section_error(code))
    result = DossierValidation(valid=False, errors=[entry])
    assert result.model_dump(mode="json")["errors"][0]["code"] == code
    assert result.valid is False


@pytest.mark.parametrize("code", ALL_CODES)
def test_any_error_category_makes_valid_true_impossible(code: str) -> None:
    entry = DossierValidationError.model_validate(section_error(code))
    with pytest.raises(ValidationError, match="valid must be true exactly when"):
        DossierValidation(valid=True, errors=[entry])


def test_valid_true_requires_no_errors_and_false_requires_some() -> None:
    assert DossierValidation(valid=True, errors=[]).valid is True
    with pytest.raises(ValidationError):
        DossierValidation(valid=False, errors=[])


@pytest.mark.parametrize("code", ["section_missing", "recommendation_mismatch", ""])
def test_undocumented_codes_are_rejected(code: str) -> None:
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(error(code=code))


@pytest.mark.parametrize("code", sorted(SECTION_LEVEL))
def test_section_level_codes_require_null_claim_id(code: str) -> None:
    with pytest.raises(ValidationError, match="claim_id must be null"):
        DossierValidationError.model_validate(error(code=code, claim_id="clm-1"))


@pytest.mark.parametrize("code", ["missing_basis", "invalid_reference", "missing_trace", "estimated_unknown"])
def test_claim_level_codes_may_name_a_claim_or_not(code: str) -> None:
    assert DossierValidationError.model_validate(error(code=code)).claim_id == "clm-1"
    assert DossierValidationError.model_validate(error(code=code, claim_id=None)).claim_id is None


@pytest.mark.parametrize("section", [0, 11, True, "3"])
def test_section_must_be_a_strict_integer_1_to_10(section: Any) -> None:
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(error(section=section))


def test_claim_id_is_required_but_nullable() -> None:
    data = error()
    del data["claim_id"]
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(data)


def test_models_reject_extra_fields_and_are_frozen() -> None:
    with pytest.raises(ValidationError):
        DossierValidationError.model_validate(error(severity="high"))
    result = DossierValidation(valid=True, errors=[])
    with pytest.raises(ValidationError):
        result.valid = False


# --- missing_section (FR-DOS-10) --------------------------------------------------


def sections(**unavailable: str | None) -> list[_SectionSummary]:
    return [_SectionSummary(n, f"s{n}" not in unavailable, unavailable.get(f"s{n}")) for n in range(1, 11)]


def codes(found: list[DossierValidationError]) -> list[tuple[str, int, str | None]]:
    return [(e.code, e.section, e.claim_id) for e in found]


def test_ten_valid_sections_have_no_errors() -> None:
    assert _check_sections(sections(s4="Not available: no route plan in this scenario")) == []


def test_missing_last_section() -> None:
    assert codes(_check_sections(sections()[:9])) == [("missing_section", 10, None)]


def test_missing_middle_section_reports_each_shifted_position() -> None:
    without_5 = [s for s in sections() if s.number != 5]
    found = _check_sections(without_5)
    assert [e.section for e in found] == [5, 6, 7, 8, 9, 10]
    assert {e.code for e in found} == {"missing_section"}


def test_reordered_sections_are_reported() -> None:
    swapped = sections()
    swapped[2], swapped[3] = swapped[3], swapped[2]
    assert codes(_check_sections(swapped)) == [("missing_section", 3, None), ("missing_section", 4, None)]


def test_duplicate_section_is_reported() -> None:
    duplicated = sections()
    duplicated[7] = _SectionSummary(7, True, None)
    assert codes(_check_sections(duplicated)) == [("missing_section", 8, None)]


def test_extra_sections_are_reported_against_section_10() -> None:
    found = _check_sections([*sections(), _SectionSummary(11, True, None)])
    assert codes(found) == [("missing_section", 10, None)]
    assert "[11]" in found[0].message


def test_empty_dossier_reports_all_ten_sections() -> None:
    assert [e.section for e in _check_sections([])] == list(range(1, 11))


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_unavailable_section_without_a_reason(reason: str | None) -> None:
    assert codes(_check_sections(sections(s7=reason))) == [("missing_section", 7, None)]


# --- invalid_recommendation (FR-DOS-04) -------------------------------------------

TF1_RANKED = ["ALT-AIR", "ALT-SEAAIR", "ALT-RAIL", "ALT-CAPE", "ALT-SUEZ"]  # CLAUDE.md §9.3
INSULIN_RANKED = ["OPT-B", "OPT-A", "OPT-C"]  # CLAUDE.md §9.1


def test_tf1_v1_recommendation_is_air() -> None:
    assert _check_recommendation("ALT-AIR", TF1_RANKED, set(TF1_RANKED)) == []
    assert codes(_check_recommendation("ALT-SEAAIR", TF1_RANKED, set(TF1_RANKED))) == [
        ("invalid_recommendation", 6, None)
    ]


def test_insulin_recommendation_skips_the_non_compliant_top_rank() -> None:
    assert _check_recommendation("OPT-A", INSULIN_RANKED, {"OPT-A", "OPT-C"}) == []
    assert codes(_check_recommendation("OPT-B", INSULIN_RANKED, {"OPT-A", "OPT-C"})) == [
        ("invalid_recommendation", 6, None)
    ]


def test_recommendation_is_null_when_nothing_is_compliant() -> None:
    assert _check_recommendation(None, INSULIN_RANKED, set()) == []
    assert _check_recommendation("OPT-A", INSULIN_RANKED, set()) != []
    assert _check_recommendation(None, INSULIN_RANKED, {"OPT-C"}) != []


def test_compliant_but_unranked_candidates_are_never_recommended() -> None:
    assert _check_recommendation(None, ["ALT-A"], {"ALT-X"}) == []
    assert _check_recommendation("ALT-X", ["ALT-A"], {"ALT-X"}) != []


def test_duplicate_ranked_ids_are_an_invalid_recommendation() -> None:
    assert codes(_check_recommendation("A", ["A", "A"], {"A"})) == [("invalid_recommendation", 6, None)]


# --- validate_dossier_structure: errors reach the contract-facing result ----------


def test_valid_dossier_structure() -> None:
    result = validate_dossier_structure(sections(), "ALT-AIR", TF1_RANKED, set(TF1_RANKED))
    assert result == DossierValidation(valid=True, errors=[])


def test_both_new_codes_appear_in_errors_and_valid_is_false() -> None:
    result = validate_dossier_structure(sections()[:9], "OPT-B", INSULIN_RANKED, {"OPT-A", "OPT-C"})
    assert result.valid is False
    assert codes(result.errors) == [("missing_section", 10, None), ("invalid_recommendation", 6, None)]


@pytest.mark.parametrize(
    "inputs",
    [
        (sections(s2=None), "ALT-AIR", TF1_RANKED, set(TF1_RANKED)),
        (sections(), "ALT-RAIL", TF1_RANKED, set(TF1_RANKED)),
        ([], None, [], set()),
    ],
    ids=["section-only", "recommendation-only", "empty"],
)
def test_any_failure_is_never_reported_as_valid(inputs: tuple[Any, ...]) -> None:
    result = validate_dossier_structure(*inputs)
    assert result.errors
    assert result.valid is False


# --- D-F: claim references equal the transitive closure ---------------------------

TR_A, TR_C, TR_Z = (trace_id_for(p) for p in ("/alt/arrival_day", "/alt/stockout_day", "/alt/z"))



def material_claim(trace_ids: list[str], fact_ids: list[str]) -> MaterialClaim:
    trace_ids = sorted(trace_ids)
    return MaterialClaim.model_validate({
        "claim_id": "clm-7", "section": 4, "kind": "quantity", "text": "Unmet demand: 0", "value": None,
        "basis": "derived", "source": "simulated",
        "supporting_inputs": [{"ref": {"kind": "run_output", "id": TR_C, "path": "/alt/stockout_day"},
                               "basis": "derived", "value": 13, "rule_ids": ["CLK-06"]}],
        "references": {"fact_ids": fact_ids, "evidence_ids": [], "quote_ids": [], "trace_ids": trace_ids},
    })


def closure(trace_ids: list[str], fact_ids: list[str]) -> ClaimReferences:
    return ClaimReferences(fact_ids=fact_ids, evidence_ids=[], quote_ids=[], trace_ids=sorted(trace_ids))


def test_claim_references_matching_the_closure_pass() -> None:
    assert _check_claim_references(material_claim([TR_A, TR_C], ["f-1"]), closure([TR_A, TR_C], ["f-1"]), ()) == []


def test_missing_upstream_trace_is_missing_trace() -> None:
    found = _check_claim_references(material_claim([TR_C], ["f-1"]), closure([TR_A, TR_C], ["f-1"]), ())
    assert codes(found) == [("missing_trace", 4, "clm-7")]


def test_missing_or_extra_ids_are_invalid_reference() -> None:
    found = _check_claim_references(material_claim([TR_A, TR_C, TR_Z], []), closure([TR_A, TR_C], ["f-1"]), ())
    assert sorted(e.code for e in found) == ["invalid_reference", "invalid_reference"]
    assert all(e.claim_id == "clm-7" and e.section == 4 for e in found)


def test_unresolvable_closure_is_invalid_reference() -> None:
    found = _check_claim_references(material_claim([TR_C], []), None, (f"cycle through trace entry {TR_C!r}",))
    assert codes(found) == [("invalid_reference", 4, "clm-7")]
    assert "cycle" in found[0].message
