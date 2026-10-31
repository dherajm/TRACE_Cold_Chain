"""Stock-out Clock rule IDs and version (spec §8; CLAUDE.md §3; C-08, owner-approved 2026-10-31).

Rule IDs name calculations for trace entries (FR-TRC-01); they do not change
any formula. They are distinct from the EC-CLK-nn edge-case test IDs.
`clock-v1` is the `clock_conventions_version` and the rule version of every
CLK rule (P-08 value for the clock, owner-approved).
"""

from app.models.versions import RuleTable

CLOCK_CONVENTIONS_VERSION = "clock-v1"
CLOCK_RULE_VERSION = CLOCK_CONVENTIONS_VERSION  # the same version, never a separate literal (CLK-V)

CLK_01 = "CLK-01"  # daily inventory projection and horizon roll-forward
CLK_02 = "CLK-02"  # days of cover
CLK_03 = "CLK-03"  # safety-stock breach day
CLK_04 = "CLK-04"  # stock-out day
CLK_05 = "CLK-05"  # last fully covered day
CLK_06 = "CLK-06"  # uncovered days, total unmet demand, minimum end-of-day inventory
CLK_07 = "CLK-07"  # S(d), extra units to avoid stock-out, its needed-by day, prevents_stockout
CLK_08 = "CLK-08"  # K(d), extra units to maintain safety stock, its needed-by day, maintains_safety_stock

CLOCK_RULE_IDS = (CLK_01, CLK_02, CLK_03, CLK_04, CLK_05, CLK_06, CLK_07, CLK_08)

# Which kernel result fields (`clock._ClockResult`) each rule produces; every field has exactly one rule.
CLOCK_RULE_OUTPUTS: dict[str, tuple[str, ...]] = {
    CLK_01: ("horizon_last_day", "horizon_empty", "projection", "ignored_receipts"),
    CLK_02: ("days_of_cover",),
    CLK_03: ("breach_day",),
    CLK_04: ("stockout_day",),
    CLK_05: ("last_fully_covered_day",),
    CLK_06: ("uncovered_days", "total_unmet_demand", "min_end_of_day_inventory"),
    CLK_07: ("stockout_deficits", "extra_to_avoid_stockout", "extra_to_avoid_stockout_needed_by", "prevents_stockout"),
    CLK_08: (
        "safety_deficits",
        "extra_to_maintain_safety_stock",
        "extra_to_maintain_safety_stock_needed_by",
        "maintains_safety_stock",
    ),
}

# Registry table (REG-1): every CLK rule carries `clock_conventions_version`.
CLOCK_RULE_TABLE = RuleTable(owner="clock", version=CLOCK_CONVENTIONS_VERSION, rule_ids=list(CLOCK_RULE_IDS))
