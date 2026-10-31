"""TF-1 through the Compliance Engine (spec §11.2; CLAUDE.md §9.3; AC-28, AC-30 to AC-33).

Every route profile is evaluated against all nine rules, ranked or not.
Recommendations ("recommended = ALT-SEAAIR" in V5, "null" in V7) are chosen
by the orchestrator from these results and are checked once it exists (M9).

The insulin fixture's compliance (AC-03: OPT-B fails only GDP-PARTNER-01)
needs supply-option attribute names, which are not defined yet (P-25, C-05).
"""

import pytest

from app.compliance.gdp_rules import INSUFFICIENT_DATA
from app.compliance.inputs import _Excursion
from tests.regression.test_tf1_variants import _variant
from tests.regression.tf1_network import compliance, failing_rules, tf1_v1_request

ALL = ("ALT-AIR", "ALT-CAPE", "ALT-RAIL", "ALT-SEAAIR", "ALT-SUEZ")
NONE_FAILING: dict[str, set[str]] = {candidate: set() for candidate in ALL}


def test_v1_every_alternative_is_compliant_with_nine_results() -> None:
    results = compliance(tf1_v1_request())
    assert failing_rules(results) == NONE_FAILING
    for result in results.values():
        assert len(result.rule_results) == 9 and result.compliant
        assert (result.rule_pack_id, result.rule_pack_version) == ("gdp_cold_chain_demo", "v2")


@pytest.mark.parametrize("variant", ["V2", "V8", "V9", "V10", "V13"])
def test_variants_that_change_no_rule_result(variant: str) -> None:
    assert failing_rules(compliance(_variant(variant))) == NONE_FAILING


def test_ac30_v3_suez_fails_transit_01_at_1272_hours() -> None:
    results = compliance(_variant("V3"))
    assert failing_rules(results) == {**NONE_FAILING, "ALT-SUEZ": {"GDP-TRANSIT-01"}}
    reason = next(r.reason for r in results["ALT-SUEZ"].rule_results if r.rule_id == "GDP-TRANSIT-01")
    assert "TCU-REEFER-1 used 1272 h, above its validated 1200 h" in reason


def test_ec_ttc_20_v4_suez_transit_01_has_insufficient_data() -> None:
    results = compliance(_variant("V4"))
    assert failing_rules(results) == {**NONE_FAILING, "ALT-SUEZ": {"GDP-TRANSIT-01"}}
    reason = next(r.reason for r in results["ALT-SUEZ"].rule_results if r.rule_id == "GDP-TRANSIT-01")
    assert reason.startswith(INSUFFICIENT_DATA)


def test_ac31_v5_air_fails_transit_01_at_138_hours() -> None:
    results = compliance(_variant("V5"))
    assert failing_rules(results) == {**NONE_FAILING, "ALT-AIR": {"GDP-TRANSIT-01"}}
    reason = next(r.reason for r in results["ALT-AIR"].rule_results if r.rule_id == "GDP-TRANSIT-01")
    assert "TCU-AIR-P1 used 138 h, above its validated 120 h" in reason


def test_ac32_v6_cold_rail_ambient_fails_only_rail_temp_04() -> None:
    results = compliance(tf1_v1_request(), ambient_overrides={"SEG-EURASIA-RAIL": (-25, 25)})
    assert failing_rules(results) == {**NONE_FAILING, "ALT-RAIL": {"GDP-TEMP-04"}}


def test_ac33_v7_shipment_excursion_fails_temp_04_for_every_alternative() -> None:
    results = compliance(tf1_v1_request(), excursions=(_Excursion(None, 12, 12, 6),))
    assert failing_rules(results) == {candidate: {"GDP-TEMP-04"} for candidate in ALL}
    assert not any(result.compliant for result in results.values())


def test_v12_excluded_air_is_still_evaluated() -> None:
    # Excluded routes are listed but not estimated, so their TCU usage is unknown.
    results = compliance(_variant("V12"))
    assert failing_rules(results) == {**NONE_FAILING, "ALT-AIR": {"GDP-TRANSIT-01"}}


def test_v11_quoted_rail_transit_has_unknown_tcu_usage_open_spec_question() -> None:
    """Open question, not a golden value.

    A quote with transit hours skips the leg timeline (TQ-01), so TT-10 has no
    TCU usage, and GDP-TRANSIT-01 fails with insufficient_data (FR-GDP-04).
    Spec §11.2 does not say RAIL becomes non-compliant in V11. This test pins
    the current behaviour until the spec defines TCU usage for quoted transit.
    """
    results = compliance(_variant("V11"))
    assert failing_rules(results) == {**NONE_FAILING, "ALT-RAIL": {"GDP-TRANSIT-01"}}
