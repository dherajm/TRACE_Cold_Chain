"""Rule-pack validation, selection, and evaluation (FR-CMP-01 to FR-CMP-05, FR-GDP-01 to FR-GDP-07; contracts §7)."""

import inspect
from dataclasses import replace
from typing import Any

import pytest

from app.compliance.framework import (
    COMPLIANCE_CONTRACT_VIOLATED,
    RULE_PACK_UNAVAILABLE,
    ComplianceContractViolated,
    RulePackUnavailable,
    _evaluate,
    _parse_rule_pack,
)
from app.compliance.gdp_rules import RULES
from app.compliance.inputs import _Carrier, _Excursion, _Node
from app.models.common import RegulatoryProfile
from tests.unit.compliance.builders import evaluate, excursion, leg, pack, raw_pack, results_of, subject, tcu


def test_the_shipped_rule_pack_is_valid() -> None:
    p = pack()
    assert (p.rule_pack_id, p.rule_pack_version) == ("gdp_cold_chain_demo", "v2")
    assert p.rule_set_version and p.rule_ids == tuple(RULES)
    assert (p.thresholds.product_min_c, p.thresholds.product_max_c, p.thresholds.freezing_max_c) == (2, 8, 0)
    assert p.regulatory_profiles == ("gdp_cold_chain",)


def test_compliant_subject_gets_nine_passing_results_and_versions() -> None:
    (result,) = evaluate(subject())
    assert [r.rule_id for r in result.rule_results] == list(RULES)
    assert len(result.rule_results) == 9 and all(r.passed for r in result.rule_results)
    assert (result.compliant, result.compliance_status) == (True, "compliant")
    assert (result.rule_pack_id, result.rule_pack_version) == ("gdp_cold_chain_demo", "v2")
    assert result.rule_set_version == pack().rule_set_version


def test_ec_gdp_02_every_failing_rule_is_reported() -> None:
    s = subject(
        legs=(leg(tcu=tcu(monitoring=False)),),
        excursions=(excursion(0, 4),),
        shipment_released=False,
        tcu_usage=None,
    )
    (result,) = evaluate(s)
    failing = {rule_id for rule_id, r in results_of(result).items() if not r.passed}
    assert failing == {"GDP-TEMP-02", "GDP-TEMP-03", "GDP-TEMP-04", "GDP-TRANSIT-01", "GDP-STATUS-01"}
    assert len(result.rule_results) == 9
    assert (result.compliant, result.compliance_status) == (False, "non_compliant")


def test_ec_gdp_06_freezing_excursion_fails_temp_02_and_temp_04() -> None:
    (result,) = evaluate(subject(excursions=(excursion(0, 5),)))
    assert {rule_id for rule_id, r in results_of(result).items() if not r.passed} == {"GDP-TEMP-02", "GDP-TEMP-04"}


def test_ec_gdp_01_missing_input_makes_the_candidate_non_compliant() -> None:
    (result,) = evaluate(subject(shipment_batch_traceable=None))
    assert results_of(result)["GDP-TRACE-01"].reason.startswith("insufficient_data")
    assert result.compliant is False


def test_results_are_ordered_by_candidate_id_and_cover_every_candidate() -> None:
    results = evaluate(subject("ALT-B"), subject("ALT-A", shipment_released=False))
    assert [(r.candidate_id, r.compliant) for r in results] == [("ALT-A", False), ("ALT-B", True)]


def test_duplicate_candidate_ids_are_a_contract_violation() -> None:
    with pytest.raises(ComplianceContractViolated) as raised:
        evaluate(subject("ALT-A"), subject("ALT-A"))
    assert raised.value.code == COMPLIANCE_CONTRACT_VIOLATED


@pytest.mark.parametrize(
    "s",
    [
        subject(excursions=(excursion(9, 3),)),  # minimum above maximum
        subject(excursions=(excursion(4, 6, leg_index=9),)),  # a leg this alternative does not have
        subject(legs=(leg(expected_ambient_min_c=30, expected_ambient_max_c=10),)),
        subject(legs=(leg(tcu=tcu(product_min_c=8, product_max_c=2)),)),
        subject(legs=(leg(tcu=tcu(ambient_min_c=40, ambient_max_c=-20)),)),
        subject(legs=(leg(1), leg(2, tcu=tcu(validated_duration_hours=10)))),  # one TCU ID, two definitions
        subject(legs=(leg(handling_hours=-1),)),
        subject(legs=(leg(1), leg(3))),  # legs not numbered 1, 2, …
        subject(tcu_usage=(("TCU-1", -5),)),
        subject(tcu_usage=(("TCU-1", 50), ("TCU-1", 80))),
        # Flags must be booleans: a truthy string such as "no" must never pass.
        subject(shipment_released="no"),
        subject(shipment_batch_traceable=0),
        subject(legs=(leg(tcu=tcu(monitoring="false")),)),
        subject(legs=(leg(carrier=_Carrier("C", "no")),)),
        subject(legs=(leg(arrival_node=_Node("N", "no")),)),
        # Temperatures and hours must be integers (CLAUDE.md §4.2).
        subject(legs=(leg(tcu=tcu(product_min_c=2.5, product_max_c=7.5)),)),
        subject(legs=(leg(expected_ambient_min_c=10.5),)),
        subject(legs=(leg(tcu=tcu(validated_duration_hours=100.0)),)),
        subject(legs=(leg(tcu=tcu(ambient_max_c=True)),)),
        subject(excursions=(excursion(3.5, 6),)),
        subject(excursions=(_Excursion(None, 4, 6, -6),)),
        # Structure: indexes are integers, usage entries are (TCU ID, hours) pairs.
        subject(legs=(leg(True),)),
        subject(excursions=(excursion(4, 6, leg_index=True),)),
        subject(tcu_usage=(("TCU-1", 5, 6),)),
        subject(tcu_usage=((5, 60),)),
    ],
)
def test_malformed_subject_data_is_a_contract_violation(s: Any) -> None:
    with pytest.raises(ComplianceContractViolated) as raised:
        evaluate(s)
    assert raised.value.code == COMPLIANCE_CONTRACT_VIOLATED


def test_evaluation_is_deterministic() -> None:
    subjects = (subject("ALT-1"), subject("ALT-2", tcu_usage=None))
    assert evaluate(*subjects) == evaluate(*subjects)


def test_fr_cmp_03_no_input_can_disable_or_override_rules() -> None:
    assert list(inspect.signature(_evaluate).parameters) == ["regulatory_profile", "packs", "subjects"]


# --- Rule-pack availability (FR-CMP-02, EC-GDP-04) -----------------------------------------------


def broken(**changes: Any) -> dict[str, Any]:
    raw = raw_pack()
    for key, value in changes.items():
        if value is None:
            del raw[key]
        else:
            raw[key] = value
    return raw


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        broken(rules=None),
        broken(rules=list(RULES)[:8]),  # a rule missing
        broken(rules=list(reversed(RULES))),
        broken(rules=list(RULES) + ["GDP-EXTRA-01"]),
        broken(thresholds={"product_min_c": 2, "product_max_c": 8}),
        broken(thresholds={"product_min_c": 2.0, "product_max_c": 8, "freezing_max_c": 0}),
        broken(thresholds={"product_min_c": 9, "product_max_c": 8, "freezing_max_c": 0}),
        broken(rule_set_version=""),
        broken(applicability={"regulatory_profiles": ["unknown_profile"]}),
        broken(applicability={"regulatory_profiles": []}),
        broken(skip_rules=["GDP-TEMP-01"]),  # an extra key, such as an override, is refused
    ],
)
def test_ec_gdp_04_invalid_rule_pack_is_unavailable(raw: Any) -> None:
    with pytest.raises(RulePackUnavailable) as raised:
        _parse_rule_pack(raw)
    assert raised.value.code == RULE_PACK_UNAVAILABLE


def test_ec_gdp_04_missing_rule_pack_means_no_candidate_is_compliant() -> None:
    with pytest.raises(RulePackUnavailable):
        _evaluate(RegulatoryProfile.GDP_COLD_CHAIN, (), (subject(),))


@pytest.mark.parametrize("changes", [{"rule_pack_version": "v1"}, {"rule_pack_id": "other_pack"}])
def test_only_gdp_cold_chain_demo_v2_is_selected(changes: dict[str, str]) -> None:
    with pytest.raises(RulePackUnavailable):
        _evaluate(RegulatoryProfile.GDP_COLD_CHAIN, (replace(pack(), **changes),), (subject(),))


def test_a_duplicated_pack_is_refused() -> None:
    with pytest.raises(RulePackUnavailable):
        _evaluate(RegulatoryProfile.GDP_COLD_CHAIN, (pack(), pack()), (subject(),))


def test_none_declared_is_not_implemented() -> None:
    # FR-CMP-04 is Should; no candidate can be marked compliant through it.
    with pytest.raises(RulePackUnavailable):
        _evaluate(RegulatoryProfile.NONE_DECLARED, (pack(),), (subject(),))
