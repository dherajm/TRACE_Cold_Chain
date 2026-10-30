"""Version references (AGENT_CONTRACTS.md §1.4).

Version string values are P-08 (analyzer, clock conventions, dataset) and C-09
(rule_set_version vs. pack version); none are fixed here.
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
    rule_packs: list[RulePackVersion]
    dataset_version: str
