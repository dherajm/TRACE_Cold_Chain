"""The `transport_disruption` analyzer's schema and coverage (spec §10.4; FR-TRN-01, FR-TRN-02, FR-TRN-06; contracts §3.7)."""

from dataclasses import replace

import pytest

from app.analyzers.transport_disruption.analyzer import TransportDisruptionAnalyzer
from app.analyzers.transport_disruption.coverage import NO_RULE_PACK
from app.interpreter.answers import _TypeConfirmation
from app.models.common import Basis, CoverageResult, ScenarioSubtype, ScenarioType, TypeStatus
from tests.unit.interpreter.builders import adapter_fact, answer, context, fact, interpret, raw, scenario_of, without

ANALYZER = TransportDisruptionAnalyzer()


def test_identity_and_types() -> None:
    assert (ANALYZER.analyzer_id, ANALYZER.version) == ("transport_disruption", "transport_disruption-v1")
    assert ANALYZER.scenario_types == (ScenarioType.TRANSPORT_DISRUPTION,)
    assert ANALYZER.subtypes == (ScenarioSubtype.ROUTE_DISRUPTION, ScenarioSubtype.PORT_DISRUPTION, ScenarioSubtype.SHIPMENT_DELAY)


def test_schema_follows_spec_10_4() -> None:
    fields = {f.name: f for f in ANALYZER.input_schema()}
    assert {name for name, f in fields.items() if f.required} == {
        "product_id", "regulatory_profile", "affected_shipment_id", "opening_inventory", "daily_demand",
        "safety_stock", "scheduled_receipts",
    }
    assert {name: f.required_group for name, f in fields.items() if f.required_group} == {
        "new_arrival_day": "current_plan_arrival/direct",
        "current_node": "current_plan_arrival/route_plan",
        "destination_node": "current_plan_arrival/route_plan",
        "ready_day": "current_plan_arrival/route_plan",
        "current_route_profile_id": "current_plan_arrival/route_plan",
        "shipment_quantity": "current_plan_arrival/route_plan",  # D3 (2026-11-01)
        "packaging_profile": "current_plan_arrival/route_plan",
        "temperature_excursions": "current_plan_arrival/route_plan",  # owner decision 2026-11-01
    }
    assert {name for name, f in fields.items() if f.allows_unknown} == {"disruptions", "shipment_quantity", "packaging_profile"}
    assert fields["new_arrival_day"].derivation == "original_arrival_day + delay_days"
    assert set(fields) >= {"original_arrival_day", "delay_days", "shipment_quantity", "packaging_profile", "mode_selection",
                           "disruptions", "weather_conditions", "temperature_excursions", "season", "ambient_overrides",
                           "cost_currency", "analysis_start_date"}
    expected_bases = {Basis.USER_PROVIDED, Basis.VERIFIED_EVIDENCE, Basis.UNVERIFIED_EVIDENCE, Basis.ASSUMPTION, Basis.SIMULATED, Basis.DERIVED}
    assert all(set(f.accepted_bases) == expected_bases for f in fields.values())
    assert not any(f.required and f.allows_unknown for f in fields.values())  # required inputs never unknown (FR-WS-13)


def test_complete_scenario_is_supported() -> None:
    assessment = ANALYZER.assess_coverage(scenario_of(interpret()))
    assert (assessment.result, assessment.missing_inputs, assessment.conflicts) == (CoverageResult.SUPPORTED, [], [])


def test_missing_inputs_need_input() -> None:
    assessment = ANALYZER.assess_coverage(scenario_of(interpret(raw(structured_facts=without("safety_stock", "new_arrival_day")))))
    assert assessment.result == CoverageResult.NEEDS_INPUT
    assert [m.input_name for m in assessment.missing_inputs] == ["safety_stock", "current_plan_arrival"]


def test_fr_trn_06_missing_regulatory_profile_needs_input() -> None:
    assessment = ANALYZER.assess_coverage(scenario_of(interpret(raw(structured_facts=without("regulatory_profile")))))
    assert assessment.result == CoverageResult.NEEDS_INPUT
    assert [m.input_name for m in assessment.missing_inputs] == ["regulatory_profile"]


@pytest.mark.parametrize("profile", ["hazmat", "none_declared"])
def test_ec_rte_07_unsupported_regulatory_profile_is_not_applicable(profile: str) -> None:
    s = scenario_of(interpret(raw(structured_facts={**without("regulatory_profile"), **fact("regulatory_profile", profile)})))
    assessment = ANALYZER.assess_coverage(s)
    assert assessment.result == CoverageResult.NOT_APPLICABLE
    assert assessment.reasons[0].startswith(f"{NO_RULE_PACK}: {profile}")


def test_conflicts_need_input() -> None:
    s = scenario_of(interpret(raw(), context(adapter_facts=(adapter_fact("product_id", "P-OTHER"),))))
    assessment = ANALYZER.assess_coverage(s)
    assert assessment.result == CoverageResult.NEEDS_INPUT
    assert [c.input_name for c in assessment.conflicts] == ["product_id"]


def test_a_conflicting_regulatory_profile_is_not_trusted() -> None:
    s = scenario_of(interpret(raw(), context(adapter_facts=(adapter_fact("regulatory_profile", "hazmat"),))))
    assert ANALYZER.assess_coverage(s).result == CoverageResult.NEEDS_INPUT  # conflict question, not coverage unavailable


@pytest.mark.parametrize("scenario_type", [ScenarioType.TARIFF_CHANGE, ScenarioType.OTHER, ScenarioType.DEMAND_SHOCK])
def test_other_types_are_not_applicable(scenario_type: ScenarioType) -> None:
    s = replace(scenario_of(interpret()), scenario_type=scenario_type)
    assert ANALYZER.assess_coverage(s).result == CoverageResult.NOT_APPLICABLE


def test_unconfirmed_type_is_not_applicable() -> None:
    s = replace(scenario_of(interpret()), type_status=TypeStatus.SUGGESTED)
    assert ANALYZER.assess_coverage(s).result == CoverageResult.NOT_APPLICABLE


def test_each_subtype_is_handled() -> None:
    for subtype in ScenarioSubtype:
        s = scenario_of(interpret({"scenario_id": "s", "description": "Suez"}))
        s = scenario_of(answer(s, type_confirmation=_TypeConfirmation("transport_disruption", subtype)))
        assert ANALYZER.assess_coverage(s).result == CoverageResult.NEEDS_INPUT  # handled; inputs still missing
