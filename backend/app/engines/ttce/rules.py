"""TTCE rule IDs, model versions, and integer arithmetic (spec §9; CLAUDE.md §4).

Rule IDs appear in reasons and, once traces exist (M7), in calculation traces
(FR-TRC-01). All arithmetic is on integers (CLAUDE.md §4.2).
"""

from app.models.versions import RuleTable

TTCE_TIME_VERSION = "ttce-time-v1"
TTCE_COST_VERSION = "ttce-cost-v1"
# The quote rules TQ-01 to TQ-03 change both cost and transit, so neither model's version
# covers them; they carry their own (V-1a, owner decision 2026-10-31).
TTCE_QUOTE_VERSION = "ttce-quote-v1"

# Transit time (spec §9.2).
TT_00 = "TT-00"  # leg travel hours from distance and planning speed
TT_01 = "TT-01"  # departure closure
TT_02 = "TT-02"  # segment capacity
TT_03 = "TT-03"  # departure-side weather
TT_04 = "TT-04"  # travel
TT_05 = "TT-05"  # arrival closure
TT_06 = "TT-06"  # node capacity
TT_07 = "TT-07"  # arrival handling
TT_08 = "TT-08"  # total transit T
TT_09 = "TT-09"  # arrival day A
TT_10 = "TT-10"  # TCU usage hours

# Cost (spec §9.3).
TC_01 = "TC-01"  # charge quantities
TC_02 = "TC-02"  # line amounts
TC_03 = "TC-03"  # conditional items
TC_04 = "TC-04"  # change fee
TC_05 = "TC-05"  # total

# Quotes (spec §9.6).
TQ_01 = "TQ-01"  # a valid quote replaces modelled cost, and transit if it has transit hours
TQ_02 = "TQ-02"  # an expired quote is not used and is flagged
TQ_03 = "TQ-03"  # a quote of unknown validity is used and listed as an uncertainty

# Registry tables (REG-1): each TTCE rule family carries its own model version.
TTCE_RULE_TABLES = (
    RuleTable(owner="ttce-time", version=TTCE_TIME_VERSION,
              rule_ids=[TT_00, TT_01, TT_02, TT_03, TT_04, TT_05, TT_06, TT_07, TT_08, TT_09, TT_10]),
    RuleTable(owner="ttce-cost", version=TTCE_COST_VERSION, rule_ids=[TC_01, TC_02, TC_03, TC_04, TC_05]),
    RuleTable(owner="ttce-quote", version=TTCE_QUOTE_VERSION, rule_ids=[TQ_01, TQ_02, TQ_03]),
)

# Spec §9.3: always listed as "not modelled".
EXCLUDED_COST_ITEMS = (
    "duties and tariffs: not modelled",
    "taxes: not modelled",
    "insurance: not modelled",
    "demurrage and detention: not modelled",
    "storage during waits: not modelled",
    "volumetric and minimum chargeable weight: not modelled",
    "currency conversion: not modelled",
)


def ceil_div(numerator: int, denominator: int) -> int:
    """Integer ceil(numerator / denominator) for a positive denominator."""
    return -(-numerator // denominator)


def round_half_up_bp(base: int, basis_points: int) -> int:
    """round_half_up(base × bp / 10,000) to the minor unit, for non-negative values (TC-02)."""
    return (base * basis_points + 5_000) // 10_000
