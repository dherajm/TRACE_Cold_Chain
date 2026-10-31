"""RunOutputs pointer layout, position catalogue, and presentation order (L-1, N-1, T-4c, PO-1)."""

import pytest

from app.models.output_layout import (
    BASELINE_ARRIVAL,
    COST_COMPARABILITY,
    POSITIONS,
    RECOMMENDED_CANDIDATE,
    alternative,
    baseline_impact,
    by_code_point,
    candidate,
    candidate_impact,
    compliance,
    declared_order,
    expand,
    fill,
    get_at,
    ranked_order,
    sequence_order,
    tcu_order,
)


def test_pointer_builders_follow_the_approved_layout() -> None:
    assert alternative("ALT-AIR", "cost", "total") == "/analyzer_output/transport_estimates/alternatives/ALT-AIR/cost/total"
    assert alternative("ALT-AIR", "legs", 0, "adjustments", "TT-01", "D-RED-SEA", "hours") == (
        "/analyzer_output/transport_estimates/alternatives/ALT-AIR/legs/0/adjustments/TT-01/D-RED-SEA/hours")
    assert baseline_impact("projection") == "/analyzer_output/baseline_impact/projection"
    assert candidate("ALT-AIR", "rank") == "/analyzer_output/recovery/candidates/ALT-AIR/rank"  # N-1
    assert candidate_impact("OPT-A", "breach_day") == "/analyzer_output/recovery/candidates/OPT-A/inventory_impact/breach_day"
    assert compliance("OPT-B", "rule_results", "GDP-PARTNER-01") == "/compliance_results/OPT-B/rule_results/GDP-PARTNER-01"
    assert (BASELINE_ARRIVAL, COST_COMPARABILITY, RECOMMENDED_CANDIDATE) == (
        "/analyzer_output/baseline_arrival", "/analyzer_output/recovery/cost_comparability", "/recommended_candidate_id")


def test_ids_are_escaped_in_pointers() -> None:
    assert alternative("EU/AS~1", "arrival_day") == "/analyzer_output/transport_estimates/alternatives/EU~1AS~01/arrival_day"


def test_catalogue_templates_are_distinct_and_well_formed() -> None:
    templates = [spec.template for spec in POSITIONS]
    assert len(templates) == len(set(templates))
    for spec in POSITIONS:
        assert spec.kinds, spec.template
        assert ("traced" in spec.kinds) == bool(spec.rule_ids or spec.rule_binding), spec.template
        assert ("alias" in spec.kinds) == (spec.alias is not None), spec.template
        assert ("intermediate" in spec.kinds) == (spec.intermediate is not None), spec.template


def test_catalogue_covers_every_traced_rule_family() -> None:
    rules = {rule for spec in POSITIONS for rule in spec.rule_ids}
    assert {f"CLK-0{n}" for n in range(1, 9)} <= rules
    assert {f"REC-RANK-0{n}" for n in range(1, 8)} | {"REC-SELECT-01", "CMP-AGG-01"} <= rules
    assert {"TT-00", "TT-07", "TT-08", "TT-09", "TT-10", "TC-01", "TC-02", "TC-03", "TC-04", "TC-05",
            "TQ-01", "TQ-02", "TQ-03"} <= rules
    assert any(spec.rule_binding == "rule_id" for spec in POSITIONS)  # GDP rule results, keyed by rule ID


def test_expand_binds_keys_and_indices_and_stops_at_null_parents() -> None:
    document = {"a": {"X": {"legs": [{"v": 1}, {"v": 2}]}, "Y": {"legs": None}}}
    found = expand(document, ("a", "{id}", "legs", "{#leg}", "v"))
    assert found == [("/a/X/legs/0/v", 1, {"id": "X", "#leg": "0"}), ("/a/X/legs/1/v", 2, {"id": "X", "#leg": "1"})]
    assert expand({"a": {"b": None}}, ("a", "b")) == [("/a/b", None, {})]  # a null leaf is a position
    assert fill(("a", "{id}", "legs", "{#leg}"), {"id": "X/Y", "#leg": "1"}) == "/a/X~1Y/legs/1"
    assert get_at(document, ("a", "X", "legs", "1", "v")) == 2 and get_at(document, ("a", "Z")) is None


# --- Presentation order (PO-1) ---------------------------------------------------------------------


def test_default_order_is_code_point_order() -> None:
    assert by_code_point(["ALT-b", "ALT-B", "ALT-é", "ALT-A"]) == ["ALT-A", "ALT-B", "ALT-b", "ALT-é"]


def test_ranked_order_puts_unranked_candidates_last_by_id() -> None:
    assert ranked_order({"OPT-C": 3, "OPT-A": 2, "OPT-B": 1, "ALT-Z": None, "ALT-Y": None}) == [
        "OPT-B", "OPT-A", "OPT-C", "ALT-Y", "ALT-Z"]


def test_rule_results_follow_the_packs_declared_order() -> None:
    declared = ["GDP-TEMP-01", "GDP-TEMP-02", "GDP-PARTNER-01"]
    assert declared_order({"GDP-PARTNER-01", "GDP-TEMP-02", "GDP-TEMP-01"}, declared) == declared
    with pytest.raises(ValueError):
        declared_order({"GDP-TEMP-01"}, declared)


def test_tcu_order_is_by_first_leg_then_id() -> None:
    assert tcu_order({"TCU-B": 1, "TCU-A": 3, "TCU-C": 1}) == ["TCU-B", "TCU-C", "TCU-A"]


def test_adjustments_follow_their_application_sequence() -> None:
    # EC-TTC-02: two TT-01 waits on one element keep separate identities and their order (T-4c).
    sequences = {("TT-01", "D-2"): 1, ("TT-01", "D-1"): 0, ("TT-05", "D-9"): 2}
    assert sequence_order(sequences) == [("TT-01", "D-1"), ("TT-01", "D-2"), ("TT-05", "D-9")]
    with pytest.raises(ValueError):
        sequence_order({("TT-01", "D-1"): 0, ("TT-01", "D-2"): 2})
