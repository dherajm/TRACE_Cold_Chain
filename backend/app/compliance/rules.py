"""Compliance Engine rule IDs owned by the engine itself (G-1, G-1v; owner decisions 2026-10-31).

`CMP-AGG-01` is the aggregate rule: a candidate is compliant if and only if every
applicable rule passes (FR-GDP-03). It is the engine's logic, not a rule pack's,
so it carries `compliance_engine_version`; which rules apply is captured by the
GDP rule results it reads. The GDP-* rules are owned by the selected rule pack
and carry its `rule_pack_version`; their thresholds appear as `config` inputs
identified by the pack's `rule_set_version` (C-09, owner decision 2026-10-31).
"""

from app.models.compliance import RulePackConfig
from app.models.versions import RuleTable

COMPLIANCE_ENGINE_VERSION = "compliance-engine-v1"

CMP_AGG_01 = "CMP-AGG-01"

# Registry table (REG-1).
COMPLIANCE_RULE_TABLE = RuleTable(owner="compliance-engine", version=COMPLIANCE_ENGINE_VERSION, rule_ids=[CMP_AGG_01])


def rule_pack_table(config: RulePackConfig) -> RuleTable:
    """Registry table for the selected pack's GDP rules, versioned by its `rule_pack_version` (C-09, REG-1)."""
    return RuleTable(owner=f"rule-pack:{config.rule_pack_id}@{config.rule_pack_version}",
                     version=config.rule_pack_version, rule_ids=list(config.rules))
