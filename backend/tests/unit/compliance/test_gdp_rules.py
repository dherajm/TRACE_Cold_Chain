"""The nine `gdp_cold_chain_demo` v2 rules for transport alternatives (spec §10.8; CLAUDE.md §6; contracts §7.5; EC-GDP).

One passing and one failing case per rule, plus `insufficient_data` cases
(FR-GDP-04). Range limits are inclusive (EC-GDP-03, EC-GDP-05).
"""

from collections.abc import Callable

import pytest

from app.compliance import gdp_rules
from app.compliance.gdp_rules import INSUFFICIENT_DATA, RULES, _RuleResult
from app.compliance.inputs import _Carrier, _Node, _TransportSubject
from tests.unit.compliance.builders import LIMITS, excursion, leg, subject, tcu

Rule = Callable[[_TransportSubject, gdp_rules._Thresholds], _RuleResult]


def check(rule: Rule, s: _TransportSubject) -> _RuleResult:
    return rule(s, LIMITS)


def assert_passes(rule: Rule, s: _TransportSubject) -> None:
    result = check(rule, s)
    assert result.passed is True and result.reason.startswith("met:"), result


def assert_fails(rule: Rule, s: _TransportSubject, contains: str = "") -> None:
    result = check(rule, s)
    assert result.passed is False and result.reason.startswith("not_met:") and contains in result.reason, result


def assert_insufficient(rule: Rule, s: _TransportSubject) -> None:
    result = check(rule, s)
    assert result.passed is False and result.reason.startswith(INSUFFICIENT_DATA), result


@pytest.mark.parametrize("rule", list(RULES.values()))
def test_every_rule_passes_for_a_fully_conforming_subject(rule: Rule) -> None:
    assert_passes(rule, subject())


@pytest.mark.parametrize("rule_id", ["GDP-TEMP-01", "GDP-TEMP-03", "GDP-TEMP-04", "GDP-PARTNER-01", "GDP-PARTNER-02", "GDP-TRANSIT-01"])
def test_leg_rules_need_at_least_one_leg(rule_id: str) -> None:
    assert_insufficient(RULES[rule_id], subject(legs=()))


# --- GDP-TEMP-01 -----------------------------------------------------------------------


@pytest.mark.parametrize(("low", "high"), [(2, 8), (3, 7), (2, 2), (8, 8)])
def test_ec_gdp_03_temp_01_product_range_limits_are_inclusive(low: int, high: int) -> None:
    assert_passes(gdp_rules.temp_01, subject(legs=(leg(tcu=tcu(product_min_c=low, product_max_c=high)),)))


@pytest.mark.parametrize(("low", "high"), [(1, 8), (2, 9), (0, 10)])
def test_ec_gdp_03_temp_01_product_range_outside_fails(low: int, high: int) -> None:
    assert_fails(gdp_rules.temp_01, subject(legs=(leg(tcu=tcu(product_min_c=low, product_max_c=high)),)), "TCU-1")


def test_temp_01_leg_without_a_tcu_fails() -> None:
    assert_fails(gdp_rules.temp_01, subject(legs=(leg(1), leg(2, tcu=None))), "leg 2 has no TCU")


def test_temp_01_missing_product_range_is_insufficient_data() -> None:
    assert_insufficient(gdp_rules.temp_01, subject(legs=(leg(tcu=tcu(product_max_c=None)),)))


# --- GDP-TEMP-02 -----------------------------------------------------------------------


def test_temp_02_excursion_above_freezing_passes() -> None:
    assert_passes(gdp_rules.temp_02, subject(excursions=(excursion(1, 12),)))


@pytest.mark.parametrize("min_c", [0, -5])
def test_temp_02_excursion_at_or_below_freezing_fails(min_c: int) -> None:
    assert_fails(gdp_rules.temp_02, subject(excursions=(excursion(min_c, 4),)))


def test_temp_02_leg_scoped_excursion_counts() -> None:
    assert_fails(gdp_rules.temp_02, subject(excursions=(excursion(-1, 4, leg_index=2),)), "leg 2")


def test_temp_02_missing_minimum_is_insufficient_data() -> None:
    assert_insufficient(gdp_rules.temp_02, subject(excursions=(excursion(None, 4),)))


# --- GDP-TEMP-03 -----------------------------------------------------------------------


def test_temp_03_tcu_without_monitoring_fails() -> None:
    assert_fails(gdp_rules.temp_03, subject(legs=(leg(tcu=tcu(monitoring=False)),)), "TCU-1")


def test_temp_03_unknown_monitoring_is_insufficient_data() -> None:
    assert_insufficient(gdp_rules.temp_03, subject(legs=(leg(tcu=tcu(monitoring=None)),)))


def test_temp_03_no_tcu_at_all_is_insufficient_data() -> None:
    assert_insufficient(gdp_rules.temp_03, subject(legs=(leg(tcu=None),)))


# --- GDP-TEMP-04 -----------------------------------------------------------------------


@pytest.mark.parametrize(("low", "high"), [(-20, 40), (0, 30), (-20, -20)])
def test_ec_gdp_05_temp_04_ambient_at_the_tcu_limit_is_within(low: int, high: int) -> None:
    assert_passes(gdp_rules.temp_04, subject(legs=(leg(expected_ambient_min_c=low, expected_ambient_max_c=high),)))


@pytest.mark.parametrize(("low", "high"), [(-25, 25), (10, 41)])
def test_temp_04_ambient_outside_the_tcu_range_fails(low: int, high: int) -> None:
    assert_fails(gdp_rules.temp_04, subject(legs=(leg(expected_ambient_min_c=low, expected_ambient_max_c=high),)), "ambient")


@pytest.mark.parametrize(("low", "high"), [(12, 12), (1, 5), (3, 9)])
def test_temp_04_excursion_outside_the_product_range_fails(low: int, high: int) -> None:
    assert_fails(gdp_rules.temp_04, subject(excursions=(excursion(low, high),)), "excursion")


@pytest.mark.parametrize(("low", "high"), [(2, 8), (4, 6)])
def test_temp_04_excursion_inside_the_product_range_passes(low: int, high: int) -> None:
    assert_passes(gdp_rules.temp_04, subject(excursions=(excursion(low, high),)))


@pytest.mark.parametrize(
    "s",
    [
        subject(legs=(leg(expected_ambient_max_c=None),)),
        subject(legs=(leg(tcu=tcu(ambient_min_c=None)),)),
        subject(legs=(leg(tcu=None),)),
        subject(excursions=(excursion(4, None),)),
    ],
)
def test_temp_04_missing_inputs_are_insufficient_data(s: _TransportSubject) -> None:
    assert_insufficient(gdp_rules.temp_04, s)


# --- GDP-PARTNER-01, GDP-PARTNER-02 ----------------------------------------------------------


def test_partner_01_unqualified_carrier_fails() -> None:
    assert_fails(gdp_rules.partner_01, subject(legs=(leg(1), leg(2, carrier=_Carrier("CAR-X", False)))), "CAR-X")


@pytest.mark.parametrize("carrier", [None, _Carrier("CAR-X", None)])
def test_partner_01_unknown_qualification_is_insufficient_data(carrier: _Carrier | None) -> None:
    assert_insufficient(gdp_rules.partner_01, subject(legs=(leg(carrier=carrier),)))


def test_partner_02_unauthorized_handling_node_fails() -> None:
    assert_fails(gdp_rules.partner_02, subject(legs=(leg(arrival_node=_Node("N-X", False)),)), "N-X")


def test_partner_02_ignores_nodes_without_handling() -> None:
    assert_passes(gdp_rules.partner_02, subject(legs=(leg(handling_hours=0, arrival_node=_Node("N-X", False)),)))


@pytest.mark.parametrize(
    "s",
    [
        subject(legs=(leg(handling_hours=None),)),
        subject(legs=(leg(arrival_node=None),)),
        subject(legs=(leg(arrival_node=_Node("N-X", None)),)),
    ],
)
def test_partner_02_missing_inputs_are_insufficient_data(s: _TransportSubject) -> None:
    assert_insufficient(gdp_rules.partner_02, s)


# --- GDP-TRANSIT-01 ----------------------------------------------------------------------


@pytest.mark.parametrize(("hours", "passes"), [(100, True), (99, True), (101, False)])
def test_transit_01_usage_at_or_below_validated_duration(hours: int, passes: bool) -> None:
    s = subject(tcu_usage=(("TCU-1", hours),))
    if passes:
        assert_passes(gdp_rules.transit_01, s)
    else:
        assert_fails(gdp_rules.transit_01, s, "101 h")


def test_ec_ttc_20_unknown_usage_is_insufficient_data() -> None:
    assert_insufficient(gdp_rules.transit_01, subject(tcu_usage=None))


@pytest.mark.parametrize(
    "s",
    [
        subject(legs=(leg(tcu=tcu(validated_duration_hours=None)),)),
        subject(tcu_usage=()),  # no usage for TCU-1
        subject(tcu_usage=(("TCU-1", 10), ("TCU-OTHER", 5))),  # usage for a TCU no leg uses
        subject(legs=(leg(tcu=None),), tcu_usage=()),
    ],
)
def test_transit_01_inconsistent_or_missing_inputs_are_insufficient_data(s: _TransportSubject) -> None:
    assert_insufficient(gdp_rules.transit_01, s)


# --- GDP-STATUS-01, GDP-TRACE-01 -------------------------------------------------------------


@pytest.mark.parametrize(("rule", "field"), [(gdp_rules.status_01, "shipment_released"), (gdp_rules.trace_01, "shipment_batch_traceable")])
def test_shipment_flags(rule: Rule, field: str) -> None:
    assert_fails(rule, subject(**{field: False}))
    assert_insufficient(rule, subject(**{field: None}))


# Only a literal True satisfies a flag, even if malformed data reaches a rule directly.
@pytest.mark.parametrize(
    ("rule", "s"),
    [
        (gdp_rules.status_01, subject(shipment_released="no")),
        (gdp_rules.trace_01, subject(shipment_batch_traceable=1)),
        (gdp_rules.temp_03, subject(legs=(leg(tcu=tcu(monitoring="yes")),))),
        (gdp_rules.partner_01, subject(legs=(leg(carrier=_Carrier("C", "yes")),))),
        (gdp_rules.partner_02, subject(legs=(leg(arrival_node=_Node("N", "yes")),))),
    ],
)
def test_a_non_boolean_flag_never_passes(rule: Rule, s: _TransportSubject) -> None:
    assert check(rule, s).passed is False


# --- Precedence ---------------------------------------------------------------------------------


def test_ec_gdp_01_missing_input_reason_wins_over_other_findings() -> None:
    s = subject(legs=(leg(1, tcu=None), leg(2, tcu=tcu(product_min_c=None))))
    result = check(gdp_rules.temp_01, s)
    assert result.reason.startswith(INSUFFICIENT_DATA) and not result.passed
