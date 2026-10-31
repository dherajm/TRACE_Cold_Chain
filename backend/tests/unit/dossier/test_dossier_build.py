"""Dossier Builder, hashing, and full validation on the TF-1 transport pipeline (spec §7.7; contracts §10; FR-DOS).

Every TF-1 dossier must validate; each validation rule must catch its fault;
the version must be reproducible and cover exactly the ADR-09B scope.
"""

import copy
from functools import cache
from typing import Any

import pytest
from pydantic import ValidationError

from app.dossier.canonical import compute_dossier_version, hash_view
from app.models.dossier_document import SECTION_TITLES, Dossier, DossierBlocked, DossierRequest, DossierSection, claim_id_for
from app.models.evidence import EvidenceRecord
from tests.regression.test_tf1_variants import _variant
from tests.regression.tf1_network import tf1_v1_request
from tests.unit.compliance.contract_builders import Pipeline
from tests.unit.dossier.contract_builders import NOW, TF1_FACTS, DossierRun, fact

SHIPMENT_EXCURSION = [{"leg_index": None, "min_c": 12, "max_c": 12, "duration_hours": 6}]


@cache
def built(name: str) -> DossierRun:
    if name == "V7":
        return DossierRun(Pipeline(tf1_v1_request(), excursions=SHIPMENT_EXCURSION))
    return DossierRun(Pipeline(_variant(name)))


def section(run: DossierRun, number: int) -> DossierSection:
    return run.dossier.sections[number - 1]


def claim_texts(run: DossierRun, number: int) -> list[str]:
    return [c.text for c in section(run, number).claims]


def codes(validation: Any) -> list[tuple[str, int]]:
    return [(e.code, e.section) for e in validation.errors]


# --- TF-1 dossiers are complete and valid ----------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "recommended"), [("V1", "ALT-AIR"), ("V4", "ALT-AIR"), ("V5", "ALT-SEAAIR"),
                                                   ("V7", None), ("V12", "ALT-SEAAIR")])
def test_tf1_dossiers_validate(name: str, recommended: str | None) -> None:
    run = built(name)
    assert run.dossier.recommended_candidate_id == recommended
    assert [s.number for s in run.dossier.sections] == list(range(1, 11))
    assert [s.title for s in run.dossier.sections] == [SECTION_TITLES[n] for n in range(1, 11)]
    assert run.validate().model_dump() == {"valid": True, "errors": []}


def test_unpopulated_sections_say_not_available_with_a_reason() -> None:
    run = built("V1")
    assert (section(run, 2).available, section(run, 2).not_available_reason) == (
        False, "No evidence records are attached to this scenario.")
    assert not section(run, 10).available and "audit log" in (section(run, 10).not_available_reason or "")


def test_claims_appear_only_in_sections_1_and_3_to_7() -> None:
    run = built("V5")
    assert {s.number for s in run.dossier.sections if s.claims} <= {1, 3, 4, 5, 6, 7}
    assert all(c.basis for s in run.dossier.sections for c in s.claims)


# --- Golden values as claims -------------------------------------------------------------------------------------------


def test_tf1_baseline_impact_claims() -> None:
    texts = claim_texts(built("V1"), 3)
    assert "Current-plan arrival: 38 day" in texts
    for expected in ("Days of cover: 12 day", "Safety-stock breach day: 11 day", "Stock-out day: 13 day",
                     "Unmet demand before arrival: 12500 inventory_units",
                     "Extra units to avoid a stock-out: 12500 inventory_units", "Needed by (avoid a stock-out): 13 day",
                     "Extra units to maintain safety stock: 13500 inventory_units",
                     "Needed by (maintain safety stock): 11 day"):
        assert expected in texts


def test_unknown_current_plan_is_shown_as_unknown() -> None:
    run = built("V4")
    claims = section(run, 3).claims
    assert [c.text for c in claims][0] == "Current-plan arrival: Unknown"
    assert all(c.basis == "unknown" and "Unknown" in c.text for c in claims)
    assert claims[1].value is None and claims[1].references.trace_ids  # the impact names its cause


def test_options_carry_every_alternatives_values() -> None:
    texts = claim_texts(built("V1"), 4)
    for expected in ("ALT-AIR transit: 90 hours", "ALT-AIR arrival day: 5 day", "ALT-AIR cost: 1367500 EUR minor units",
                     "ALT-SUEZ arrival day: 38 day", "ALT-SUEZ cost: 450000 EUR minor units", "ALT-AIR rank: 1",
                     "ALT-SUEZ rank: 5"):
        assert expected in texts


def test_excluded_alternatives_have_no_number_claims_but_keep_their_status() -> None:
    run = built("V12")
    assert not any(t.startswith("ALT-AIR transit") or t.startswith("ALT-AIR cost") for t in claim_texts(run, 4))
    row = next(r for r in section(run, 4).content["candidates"] if r["candidate_id"] == "ALT-AIR")  # type: ignore[union-attr]
    assert (row["estimate_status"], row["evaluable"]) == ("excluded", False)


def test_compliance_section_has_every_rule_result_for_every_candidate() -> None:
    run = built("V5")
    assert len(section(run, 5).claims) == 5 * (9 + 1)
    assert "ALT-AIR fails GDP-TRANSIT-01: not_met: TCU-AIR-P1 used 138 h, above its validated 120 h" in claim_texts(run, 5)
    assert section(run, 5).content["rule_set_version"] == "gdp_cold_chain_demo-v2-thresholds-1"


def test_recommendation_rationale_is_a_template_over_keys_and_rules() -> None:
    run = built("V5")
    content = section(run, 6).content
    assert content["recommended_candidate_id"] == "ALT-SEAAIR"
    assert str(content["rationale"]).startswith("ALT-SEAAIR is the highest-ranked compliant candidate (rank 2)")
    assert {"ALT-SEAAIR rank: 2", "ALT-SEAAIR arrival: Day 19", "ALT-SEAAIR passes all 9 rules"} <= set(claim_texts(run, 6))


def test_no_recommendation_is_a_traced_null() -> None:
    run = built("V7")
    (claim,) = section(run, 6).claims
    assert run.dossier.recommended_candidate_id is None and claim.value is None and claim.references.trace_ids


def test_alternatives_explain_why() -> None:
    rows = {r["candidate_id"]: r["why"] for r in section(built("V5"), 7).content["candidates"]}  # type: ignore[union-attr]
    assert rows["ALT-AIR"] == "not compliant: fails GDP-TRANSIT-01"
    assert rows["ALT-RAIL"].startswith("ranks below ALT-SEAAIR on ")
    v4 = {r["candidate_id"]: r["why"] for r in section(built("V4"), 7).content["candidates"]}  # type: ignore[union-attr]
    assert v4["ALT-SUEZ"].startswith("not ranked: transit_unknown")


def test_limitations_list_conventions_unknowns_and_the_ttce_limits() -> None:
    content = section(built("V4"), 8).content
    assert any("illustrative model assumptions" in c for c in content["model_conventions"])  # type: ignore[union-attr]
    assert content["ttce_limitations"] and content["excluded_cost_items"]
    assert any(u.startswith("ALT-SUEZ:") for u in content["unknown_inputs"])  # type: ignore[union-attr]
    assert content["simulated_data_notice"] and built("V4").dossier.simulated_notice


def test_approval_section_lists_compliant_candidates_and_the_version() -> None:
    run = built("V5")
    content = section(run, 9).content
    assert content["approvable_candidate_ids"] == ["ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR", "ALT-SUEZ"]
    assert (content["required_role"], content["dossier_version"]) == ("approver", run.dossier.dossier_version)


def test_scenario_facts_are_claims_and_identifiers_are_listed() -> None:
    run = built("V1")
    assert claim_texts(run, 1) == ["opening_inventory: 6000 inventory_units", "daily_demand: 500 inventory_units_per_day",
                                   "safety_stock: 1000 inventory_units"]
    product = next(r for r in section(run, 1).content["facts"] if r["name"] == "product_id")  # type: ignore[union-attr]
    assert product["value"] == "P-1" and "claim_id" not in product


def test_scheduled_receipts_become_one_claim_per_day_and_quantity() -> None:
    facts = [*TF1_FACTS[:-1], fact("f-receipts", "scheduled_receipts", [{"day": 3, "quantity": 400}], "inventory_units")]
    run = DossierRun(built("V1").pipeline, facts=facts)
    assert {"scheduled_receipts 1 day: 3 day", "scheduled_receipts 1 quantity: 400 inventory_units"} <= set(claim_texts(run, 1))
    receipt = next(c for c in section(run, 1).claims if c.text.startswith("scheduled_receipts 1 day"))
    assert receipt.supporting_inputs[0].ref.path == "/0/day"


def test_a_derived_fact_without_its_derivation_trace_is_blocked() -> None:
    derived = fact("f-arrival", "new_arrival_day", 15, "day", basis="derived", extraction_method="derived",
                   derived_from=["f-a", "f-b"], supporting_inputs=[{
                       "ref": {"kind": "fact", "id": "f-a", "path": None}, "basis": "user_provided", "value": 9,
                       "rule_ids": ["SEN-DER-01"]}])
    with pytest.raises(DossierBlocked, match="no SEN-DER-01 trace entry"):
        DossierRun(built("V1").pipeline, facts=[*TF1_FACTS, derived])


def test_evidence_is_listed_and_unverified_evidence_is_a_limitation() -> None:
    record = EvidenceRecord.model_validate({
        "evidence_id": "ev-1", "source_type": "carrier_advisory", "source_reference": "Advisory 12", "locator": None,
        "locator_unavailable_reason": "printed notice", "published_at": None, "observed_at": None, "retrieved_at": None,
        "claims": [{"statement": "Red Sea closed", "field": None, "value": None, "unit": None}], "excerpt": None,
        "limitations": "single source", "supersedes": None, "verification_status": "unverified", "verified_by": None,
        "verified_at": None, "recorded_by": "user-1", "recorded_at": NOW, "source": "user_input"})
    run = DossierRun(built("V1").pipeline, evidence=[record])
    assert section(run, 2).available and section(run, 2).content["records"][0]["published_at"] is None  # type: ignore[index]
    assert section(run, 8).content["unverified_evidence"] == ["ev-1"]
    assert run.validate().valid


# --- dossier_version (FR-DOS-07; ADR-09A/B) ------------------------------------------------------------------------------


def test_version_is_the_hash_of_the_hash_view_and_is_reproducible() -> None:
    first, again = built("V1"), DossierRun(built("V1").pipeline)
    assert first.dossier.dossier_version == compute_dossier_version(first.dossier) == again.dossier.dossier_version
    assert DossierRun(Pipeline(_variant("V1"))).dossier.dossier_version == first.dossier.dossier_version


def test_hash_view_scope_is_sections_1_to_9_and_versions() -> None:
    view = hash_view(built("V1").dossier)
    assert set(view) == {"sections", "versions"} and [s["number"] for s in view["sections"]] == list(range(1, 10))
    assert "dossier_version" not in view["sections"][8]["content"]


@pytest.mark.parametrize("change", [
    {"run_id": "run-2"}, {"variant_id": "var-2"}, {"generated_at": "2026-11-01T00:00:00+00:00"}])
def test_excluded_fields_do_not_change_the_version(change: dict[str, str]) -> None:
    data = {**built("V1").dossier.model_dump(mode="json"), **change}
    data["sections"][9] = {**data["sections"][9], "not_available_reason": "rendered elsewhere"}
    assert compute_dossier_version(data) == built("V1").dossier.dossier_version


def test_any_content_change_gives_a_new_version() -> None:
    assert built("V1").dossier.dossier_version != built("V5").dossier.dossier_version
    data = built("V1").dossier.model_dump(mode="json")
    data["sections"][5]["content"]["rationale"] = "edited"
    assert compute_dossier_version(data) != built("V1").dossier.dossier_version


def test_claim_ids_are_derived_from_section_and_key() -> None:
    run = built("V1")
    assert section(run, 3).claims[0].claim_id == claim_id_for(3, "baseline_arrival")
    assert all(c.claim_id.startswith("cl-") for s in run.dossier.sections for c in s.claims)


# --- Validation catches every fault (contracts §10.6) --------------------------------------------------------------------


def dossier_json(name: str = "V1") -> dict[str, Any]:
    return copy.deepcopy(built(name).dossier.model_dump(mode="json"))


def first_claim(data: dict[str, Any], number: int, index: int = 0) -> dict[str, Any]:
    return data["sections"][number - 1]["claims"][index]  # type: ignore[no-any-return]


def test_an_injected_claim_without_a_basis_fails() -> None:
    # AC-23: the decision would not reach PENDING_APPROVAL.
    data = dossier_json()
    del first_claim(data, 3)["basis"]
    validation = built("V1").validate(data)
    assert not validation.valid and codes(validation) == [("missing_basis", 3)]


def test_value_and_claim_provenance_must_match() -> None:
    data = dossier_json()
    first_claim(data, 3)["source"] = "user_input"
    assert codes(built("V1").validate(data)) == [("missing_basis", 3)]


def test_derived_claim_needs_inputs_and_traces() -> None:
    data = dossier_json()
    claim = first_claim(data, 5)
    claim["references"]["trace_ids"] = []
    assert ("missing_trace", 5) in codes(built("V1").validate(data))
    claim["supporting_inputs"] = []
    assert ("missing_basis", 5) in codes(built("V1").validate(data))


def test_a_trace_missing_from_the_closure_is_missing_trace() -> None:
    data = dossier_json()
    claim = first_claim(data, 3, 3)  # stock-out day: its closure includes the projection and the TT entries
    own = claim["value"]["trace_id"]
    upstream = [t for t in claim["references"]["trace_ids"] if t != own]
    assert upstream
    claim["references"]["trace_ids"] = sorted([own, *upstream[1:]])
    assert codes(built("V1").validate(data)) == [("missing_trace", 3)]


def test_unresolvable_or_extra_references_are_invalid() -> None:
    data = dossier_json()
    first_claim(data, 1)["references"]["fact_ids"] = ["f-nowhere", "f-opening"]
    assert ("invalid_reference", 1) in codes(built("V1").validate(data))


def test_an_unknown_claim_must_not_carry_a_value_and_must_say_unknown() -> None:
    data = dossier_json("V4")
    claim = first_claim(data, 3)
    claim["text"] = "Current-plan arrival: Day 38"
    assert codes(built("V4").validate(data)) == [("estimated_unknown", 3)]
    claim["value"]["value"] = 38
    assert ("estimated_unknown", 3) in codes(built("V4").validate(data))


def test_a_claim_outside_the_claim_sections_is_invalid() -> None:
    data = dossier_json()
    data["sections"][7]["claims"] = [first_claim(data, 3)]
    assert ("invalid_reference", 8) in codes(built("V1").validate(data))


@pytest.mark.parametrize("change", [lambda d: d["sections"].pop(4),
                                    lambda d: d["sections"][1].update(not_available_reason=None)])
def test_missing_or_unexplained_sections_fail(change: Any) -> None:
    data = dossier_json()
    change(data)
    assert ("missing_section", 5 if len(data["sections"]) == 9 else 2) in codes(built("V1").validate(data))


def test_a_wrong_recommendation_fails() -> None:
    data = dossier_json("V5")
    data["recommended_candidate_id"] = "ALT-AIR"  # ranked first but not compliant
    assert ("invalid_recommendation", 6) in codes(built("V5").validate(data))
    data = dossier_json("V5")
    data["sections"][5]["content"]["recommended_candidate_id"] = "ALT-RAIL"
    assert codes(built("V5").validate(data)) == [("invalid_recommendation", 6)]


def test_run_trace_gaps_are_missing_trace_in_their_section() -> None:
    run = built("V1")
    from app.dossier.validator import validate_dossier

    validation = validate_dossier(run.dossier, resolve=run.resolve, known=run.known(), recovery=run.pipeline.planner,
                                  compliance=run.pipeline.compliance,
                                  trace_gaps=[("/compliance_results/ALT-AIR/compliant", "no trace entry produces this position")])
    assert codes(validation) == [("missing_trace", 5)]


def test_validation_never_raises_and_errors_are_sorted() -> None:
    data = dossier_json()
    del first_claim(data, 5)["basis"]
    data["recommended_candidate_id"] = "ALT-SUEZ"
    data["sections"].pop()
    errors = built("V1").validate(data).errors
    assert [(e.section, e.claim_id or "") for e in errors] == sorted((e.section, e.claim_id or "") for e in errors)


# --- Models ------------------------------------------------------------------------------------------------------------


def test_section_and_dossier_models_hold_their_rules() -> None:
    good = section(built("V1"), 3).model_dump(mode="json")
    with pytest.raises(ValidationError):
        DossierSection.model_validate({**good, "available": False})
    with pytest.raises(ValidationError):
        DossierSection.model_validate({**good, "number": 4})
    with pytest.raises(ValidationError):
        Dossier.model_validate({**built("V1").dossier.model_dump(mode="json"), "dossier_version": "abc"})
    assert Dossier.model_validate_json(built("V1").dossier.model_dump_json()) == built("V1").dossier


def test_request_rules() -> None:
    data = built("V1").request.model_dump(mode="json")
    with pytest.raises(ValidationError):
        DossierRequest.model_validate({**data, "transport_section_note": "Not available"})
    with pytest.raises(ValidationError):
        DossierRequest.model_validate({**data, "compliance_results": {}})


# --- EC-DOS-04: no candidate has a cost --------------------------------------------------------------------------------


def test_ec_dos_04_no_cost_says_not_available_with_a_reason() -> None:
    from dataclasses import replace

    from app.dossier.builder import NO_COST_NOTE
    from app.engines.ttce.inputs import UNKNOWN

    v1 = tf1_v1_request()
    run = DossierRun(Pipeline(replace(v1, shipment=replace(v1.shipment, quantity=UNKNOWN))))
    assert run.validate().valid
    options = section(run, 4).content
    assert options["cost_note"] == NO_COST_NOTE
    for row in options["candidates"]:  # type: ignore[union-attr]
        assert "shipment quantity or packaging unknown" in row["cost_not_available_reason"]
    assert all(c.text.endswith("cost: Unknown") for c in section(run, 4).claims if " cost: " in c.text)


def test_ec_dos_04_note_is_absent_when_a_cost_is_known() -> None:
    options = section(built("V1"), 4).content
    assert options["cost_note"] is None
    assert all(row["cost_not_available_reason"] is None for row in options["candidates"])  # type: ignore[union-attr]
