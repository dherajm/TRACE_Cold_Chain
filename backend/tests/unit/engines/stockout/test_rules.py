"""Stock-out Clock rule IDs and version (spec §8.3; CLAUDE.md §3.3; C-08 resolved)."""

import re
from dataclasses import fields

from app.engines.stockout import rules
from app.engines.stockout.clock import _ClockResult


def test_rule_ids_are_exactly_the_approved_eight() -> None:
    assert rules.CLOCK_RULE_IDS == ("CLK-01", "CLK-02", "CLK-03", "CLK-04", "CLK-05", "CLK-06", "CLK-07", "CLK-08")
    assert (rules.CLK_01, rules.CLK_08) == ("CLK-01", "CLK-08")


def test_version_is_clock_v1_for_conventions_and_every_rule() -> None:
    assert rules.CLOCK_CONVENTIONS_VERSION == "clock-v1"
    assert rules.CLOCK_RULE_VERSION == "clock-v1"


def test_rule_ids_are_not_edge_case_ids() -> None:
    assert not any(re.fullmatch(r"EC-CLK-\d+a?", rule_id) for rule_id in rules.CLOCK_RULE_IDS)


def test_every_kernel_output_belongs_to_exactly_one_rule() -> None:
    mapped = [name for outputs in rules.CLOCK_RULE_OUTPUTS.values() for name in outputs]
    assert len(mapped) == len(set(mapped))
    assert set(mapped) == {f.name for f in fields(_ClockResult)}
    assert tuple(rules.CLOCK_RULE_OUTPUTS) == rules.CLOCK_RULE_IDS


def test_rules_map_to_their_approved_meanings() -> None:
    outputs = rules.CLOCK_RULE_OUTPUTS
    assert "projection" in outputs["CLK-01"]
    assert outputs["CLK-02"] == ("days_of_cover",)
    assert outputs["CLK-03"] == ("breach_day",)
    assert outputs["CLK-04"] == ("stockout_day",)
    assert outputs["CLK-05"] == ("last_fully_covered_day",)
    assert set(outputs["CLK-06"]) == {"uncovered_days", "total_unmet_demand", "min_end_of_day_inventory"}
    assert {"stockout_deficits", "extra_to_avoid_stockout", "prevents_stockout"} <= set(outputs["CLK-07"])
    assert {"safety_deficits", "extra_to_maintain_safety_stock", "maintains_safety_stock"} <= set(outputs["CLK-08"])
