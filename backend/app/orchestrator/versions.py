"""The run's `VersionSet` (spec §7.5 Run versions; ARCH-09; P-08): every component's version constant and the
selected rule pack (C-09), never request content."""

from app.analyzers.transport_disruption.schema import ANALYZER_ID, ANALYZER_VERSION
from app.compliance.rules import COMPLIANCE_ENGINE_VERSION
from app.engines.stockout.rules import CLOCK_CONVENTIONS_VERSION
from app.engines.ttce.rules import TTCE_COST_VERSION, TTCE_QUOTE_VERSION, TTCE_TIME_VERSION
from app.interpreter.rules import INTERPRETER_DERIVATION_VERSION
from app.models.compliance import RulePackConfig
from app.models.versions import RulePackVersion, VersionSet
from app.recovery.rules import RECOVERY_PLANNER_VERSION


def run_versions(rule_pack: RulePackConfig, dataset_version: str) -> VersionSet:
    return VersionSet(
        analyzer_id=ANALYZER_ID, analyzer_version=ANALYZER_VERSION, ttce_time_version=TTCE_TIME_VERSION,
        ttce_cost_version=TTCE_COST_VERSION, ttce_quote_version=TTCE_QUOTE_VERSION,
        clock_conventions_version=CLOCK_CONVENTIONS_VERSION, recovery_planner_version=RECOVERY_PLANNER_VERSION,
        compliance_engine_version=COMPLIANCE_ENGINE_VERSION,
        interpreter_derivation_version=INTERPRETER_DERIVATION_VERSION,
        rule_packs=[RulePackVersion(rule_pack_id=rule_pack.rule_pack_id, rule_pack_version=rule_pack.rule_pack_version,
                                    rule_set_version=rule_pack.rule_set_version)],
        dataset_version=dataset_version)
