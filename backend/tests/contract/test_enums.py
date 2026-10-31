"""Shared enums contain exactly the documented values (AGENT_CONTRACTS.md §1.1)."""

from enum import StrEnum

import pytest

from app.models import common

EXPECTED: dict[type[StrEnum], set[str]] = {
    common.Basis: {
        "user_provided", "verified_evidence", "unverified_evidence",
        "assumption", "simulated", "derived", "unknown",
    },
    common.Source: {"simulated", "user_input", "sap_hana_cloud", "sap_genai_hub", "trace_workflow"},
    common.AssumptionKind: {"user", "model_convention"},
    common.DecisionState: {
        "RECEIVED", "NEEDS_CLARIFICATION", "COVERAGE_UNAVAILABLE", "DETECTED", "ASSESSED",
        "OPTIONS_GENERATED", "COMPLIANCE_CHECKED", "PENDING_APPROVAL", "APPROVED",
        "REJECTED", "EXECUTED_SIMULATED", "WITHDRAWN",
    },
    common.ScenarioType: {"transport_disruption", "tariff_change", "supplier_outage", "demand_shock", "other"},
    common.ScenarioSubtype: {"route_disruption", "port_disruption", "shipment_delay"},
    common.TypeStatus: {"declared", "suggested", "confirmed", "unknown"},
    common.ExtractionMethod: {
        "structured_input", "clarification_answer", "workspace_edit",
        "key_value_parse", "llm_proposed", "adapter", "derived",
    },
    common.Confirmation: {"confirmed", "proposed"},
    common.CoverageResult: {"supported", "needs_input", "not_applicable"},
    common.EvidenceSourceType: {
        "official_notice", "carrier_advisory", "carrier_quote", "news_article",
        "internal_document", "user_upload", "simulated_fixture", "sap_system",
    },
    common.VerificationStatus: {"unverified", "human_verified", "simulated"},
    common.RegulatoryProfile: {"gdp_cold_chain", "none_declared"},
    common.ModeClass: {"air", "ocean", "road", "rail", "multimodal"},
    common.LegMode: {"air", "ocean", "road", "rail"},
    common.NodeType: {"site", "port", "airport", "rail_terminal", "hub"},
    common.TcuType: {"active", "passive"},
    common.DisruptionKind: {"closure", "capacity_restriction"},
    common.ChargeBasis: {"per_kg", "per_pallet", "per_container", "per_shipment", "pct_of"},
    common.CostCategory: {
        "freight", "surcharge", "handling_and_transshipment",
        "temperature_control", "pre_and_on_carriage", "change_fee",
    },
    common.EstimateStatus: {"estimated", "cost_unknown", "transit_unknown", "unavailable", "excluded"},
    common.OptionType: {"expedite", "alternate_supplier", "stock_transfer"},
    common.CandidateKind: {"transport_alternative", "supply_option"},
    common.Role: {"planner", "approver"},
    common.ClaimKind: {
        "number", "date", "time", "quantity", "cost", "duration", "compliance_result", "external_event_statement",
    },
}


@pytest.mark.parametrize("enum_cls", list(EXPECTED), ids=lambda e: e.__name__)
def test_enum_has_exactly_documented_values(enum_cls: type[StrEnum]) -> None:
    assert {member.value for member in enum_cls} == EXPECTED[enum_cls]


def test_every_enum_in_common_is_covered() -> None:
    defined = {
        obj for obj in vars(common).values()
        if isinstance(obj, type) and issubclass(obj, StrEnum) and obj is not StrEnum
    }
    assert defined == set(EXPECTED)

