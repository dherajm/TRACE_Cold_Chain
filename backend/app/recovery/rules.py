"""Recovery Planner rule IDs and version (spec §10.7; CLAUDE.md §5; C-11, owner-approved 2026-10-31).

Rule IDs name the ranking keys and the recommendation selection rule for
trace entries (FR-TRC-01, FR-TRC-02); they do not change ranking. Candidate
IDs compare by Unicode code point (P-27, owner-confirmed) and are unique
(P-26). `recovery-planner-v1` is the rule version of every REC rule.
"""

from app.models.versions import RuleTable

RECOVERY_PLANNER_VERSION = "recovery-planner-v1"

REC_RANK_01 = "REC-RANK-01"  # prevents_stockout true first
REC_RANK_02 = "REC-RANK-02"  # maintains_safety_stock true first
REC_RANK_03 = "REC-RANK-03"  # lower resulting total unmet demand before arrival
REC_RANK_04 = "REC-RANK-04"  # earlier arrival day
REC_RANK_05 = "REC-RANK-05"  # lower cost; unknown after every known cost
REC_RANK_06 = "REC-RANK-06"  # candidate ID ascending, by Unicode code point
# Rank assignment (R-1, owner decision 2026-10-31): evaluable candidates get 1-based ranks in the
# lexicographic order of REC-RANK-01 to REC-RANK-06; candidates that cannot be evaluated get rank null.
REC_RANK_07 = "REC-RANK-07"

# Highest-ranked compliant candidate, or None if no ranked candidate is compliant.
# Applied after compliance by the orchestrator; ranking itself never uses compliance.
REC_SELECT_01 = "REC-SELECT-01"

RANKING_RULE_IDS = (REC_RANK_01, REC_RANK_02, REC_RANK_03, REC_RANK_04, REC_RANK_05, REC_RANK_06)

# The ranking-key field (`ranking._RankingKeys`) each ranking rule orders by, in precedence order.
RANKING_RULE_KEYS: dict[str, str] = {
    REC_RANK_01: "k1_prevents_stockout",
    REC_RANK_02: "k2_maintains_safety_stock",
    REC_RANK_03: "k3_total_unmet",
    REC_RANK_04: "k4_arrival_day",
    REC_RANK_05: "k5_cost",
    REC_RANK_06: "k6_candidate_id",
}

# Registry table (REG-1): every REC rule carries `recovery_planner_version`.
RECOVERY_RULE_TABLE = RuleTable(
    owner="recovery-planner", version=RECOVERY_PLANNER_VERSION,
    rule_ids=[*RANKING_RULE_IDS, REC_RANK_07, REC_SELECT_01],
)
