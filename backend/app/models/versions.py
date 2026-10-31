"""Version references (AGENT_CONTRACTS.md §1.4).

Values are set by the components that own them, not here: `clock-v1`
(app.engines.stockout.rules) and `recovery-planner-v1` (app.recovery.rules)
are owner-approved; the analyzer and dataset values are P-08 defaults, and
rule_set_version vs. pack version is C-09.
"""

from app.models.common import ContractModel


class RulePackVersion(ContractModel):
    rule_pack_id: str
    rule_pack_version: str
    rule_set_version: str


class VersionSet(ContractModel):
    analyzer_id: str
    analyzer_version: str
    ttce_time_version: str
    ttce_cost_version: str
    clock_conventions_version: str
    recovery_planner_version: str
    rule_packs: list[RulePackVersion]
    dataset_version: str
