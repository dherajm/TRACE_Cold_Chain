"""Rule-version registry (REG-1, V-1a, G-1v, CLK-V; owner decisions 2026-10-31)."""

import ast
from pathlib import Path
from typing import Any

import pytest

from app.compliance.rules import CMP_AGG_01, COMPLIANCE_ENGINE_VERSION, COMPLIANCE_RULE_TABLE
from app.engines.stockout.rules import CLOCK_CONVENTIONS_VERSION, CLOCK_RULE_IDS, CLOCK_RULE_TABLE, CLOCK_RULE_VERSION
from app.engines.ttce.rules import TQ_01, TTCE_QUOTE_VERSION, TTCE_RULE_TABLES
from app.interpreter.rules import DERIVATION_RULE_TABLE, INTERPRETER_DERIVATION_VERSION, SEN_DER_01
from app.models.versions import RuleTable, VersionSet
from app.recovery.rules import REC_RANK_07, REC_SELECT_01, RECOVERY_PLANNER_VERSION, RECOVERY_RULE_TABLE
from app.traces.registry import RuleRegistryError, compose_rule_versions

APP_DIR = Path(__file__).resolve().parents[3] / "app"
ALL_TABLES = (*TTCE_RULE_TABLES, CLOCK_RULE_TABLE, RECOVERY_RULE_TABLE, COMPLIANCE_RULE_TABLE, DERIVATION_RULE_TABLE)


def versions(**overrides: Any) -> VersionSet:
    return VersionSet.model_validate({
        "analyzer_id": "transport_disruption", "analyzer_version": "a-1", "ttce_time_version": "ttce-time-v1",
        "ttce_cost_version": "ttce-cost-v1", "ttce_quote_version": TTCE_QUOTE_VERSION,
        "clock_conventions_version": CLOCK_CONVENTIONS_VERSION, "recovery_planner_version": RECOVERY_PLANNER_VERSION,
        "compliance_engine_version": COMPLIANCE_ENGINE_VERSION,
        "interpreter_derivation_version": INTERPRETER_DERIVATION_VERSION, "rule_packs": [], "dataset_version": "d-1",
        **overrides,
    })


def test_engine_tables_compose_into_one_registry() -> None:
    registry = compose_rule_versions(ALL_TABLES, versions=versions())
    assert registry.version_of("TT-09") == "ttce-time-v1"
    assert registry.version_of("TC-05") == "ttce-cost-v1"
    assert registry.version_of(TQ_01) == "ttce-quote-v1"  # V-1a
    assert registry.version_of("CLK-04") == "clock-v1"
    assert registry.version_of(REC_RANK_07) == registry.version_of(REC_SELECT_01) == "recovery-planner-v1"  # R-1
    assert registry.version_of(CMP_AGG_01) == "compliance-engine-v1"  # G-1v
    assert registry.version_of(SEN_DER_01) == INTERPRETER_DERIVATION_VERSION == "sen-derivation-v1"  # FR-SEN-11
    assert registry.owners[SEN_DER_01] == "scenario-interpreter"
    assert registry.version_of("GDP-TEMP-01") is None  # joins through the selected pack (C-09)
    assert len(registry.versions) == 11 + 5 + 3 + 8 + 8 + 1 + 1


def test_registry_is_read_only() -> None:
    registry = compose_rule_versions(ALL_TABLES, versions=versions())
    with pytest.raises(TypeError):
        registry.versions["TT-09"] = "x"  # type: ignore[index]


def test_a_rule_with_two_owners_is_rejected() -> None:
    stray = RuleTable(owner="compliance-engine", version=COMPLIANCE_ENGINE_VERSION, rule_ids=["CLK-04"])
    with pytest.raises(RuleRegistryError, match="'CLK-04' is owned by both 'clock' and 'compliance-engine'"):
        compose_rule_versions([CLOCK_RULE_TABLE, stray], versions=versions())


def test_an_owner_with_two_tables_is_rejected() -> None:
    second = RuleTable(owner="clock", version=CLOCK_CONVENTIONS_VERSION, rule_ids=["CLK-99"])
    with pytest.raises(RuleRegistryError, match="more than one rule table"):
        compose_rule_versions([CLOCK_RULE_TABLE, second], versions=versions())


@pytest.mark.parametrize(("field", "owner"), [("clock_conventions_version", "clock"), ("ttce_quote_version", "ttce-quote"),
                                             ("compliance_engine_version", "compliance-engine")])
def test_a_version_the_run_does_not_record_is_rejected(field: str, owner: str) -> None:
    with pytest.raises(RuleRegistryError, match=f"owner '{owner}' declares version"):
        compose_rule_versions(ALL_TABLES, versions=versions(**{field: "other-v9"}))


def test_clock_rules_carry_the_conventions_version() -> None:
    # CLK-V: compared by value, never by identity.
    assert CLOCK_RULE_VERSION == CLOCK_CONVENTIONS_VERSION == CLOCK_RULE_TABLE.version
    assert CLOCK_RULE_TABLE.rule_ids == list(CLOCK_RULE_IDS)


def _string_constants(value: str) -> list[str]:
    """Modules where `value` appears as a string constant other than a docstring."""
    found = []
    for path in sorted(APP_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text())
        docstrings = {id(node.value) for node in ast.walk(tree)
                      if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
        found += [str(path.relative_to(APP_DIR)) for node in ast.walk(tree)
                  if isinstance(node, ast.Constant) and node.value == value and id(node) not in docstrings]
    return found


@pytest.mark.parametrize("literal", ["clock-v1", "recovery-planner-v1", "ttce-time-v1", "ttce-cost-v1", "ttce-quote-v1",
                                     "compliance-engine-v1"])
def test_each_component_version_is_written_once(literal: str) -> None:
    # One literal per version, so no second, independently evolving copy exists (CLK-V).
    assert len(_string_constants(literal)) == 1, _string_constants(literal)
