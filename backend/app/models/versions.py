"""Version references and rule tables (AGENT_CONTRACTS.md §1.4; REG-1).

Values are set by the components that own them, not here: `clock-v1`
(app.engines.stockout.rules), `recovery-planner-v1` (app.recovery.rules),
`ttce-time-v1`, `ttce-cost-v1` and `ttce-quote-v1` (app.engines.ttce.rules; V-1a),
`compliance-engine-v1` (app.compliance.rules; G-1v), and `sen-derivation-v1`
(app.interpreter.rules; SEN-DER-01) are owner-approved; the
analyzer and dataset values are P-08 defaults. A rule pack's `rule_pack_version`
and `rule_set_version` are distinct and both recorded (C-09, owner decision).

A `RuleTable` declares which rule IDs one owner versions. GDP rules are owned by
the selected rule pack, named `rule-pack:<rule_pack_id>@<rule_pack_version>`, and
carry its `rule_pack_version`; the run must record that pack (C-09).
"""

from typing import Annotated, Literal

from pydantic import Field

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
    ttce_quote_version: str  # V-1a: TQ-01 to TQ-03
    clock_conventions_version: str
    recovery_planner_version: str
    compliance_engine_version: str  # G-1v: CMP-AGG-01
    interpreter_derivation_version: str  # SEN-DER-01 (FR-SEN-11; owner decision 2026-10-31)
    rule_packs: list[RulePackVersion]
    dataset_version: str


RuleOwner = Literal["ttce-time", "ttce-cost", "ttce-quote", "clock", "recovery-planner", "compliance-engine",
                    "scenario-interpreter"]
RulePackOwner = Annotated[str, Field(pattern=r"^rule-pack:[^@\s]+@\S+$")]  # rule-pack:<id>@<version>

_OWNER_FIELDS: dict[str, str] = {
    "ttce-time": "ttce_time_version",
    "ttce-cost": "ttce_cost_version",
    "ttce-quote": "ttce_quote_version",
    "clock": "clock_conventions_version",
    "recovery-planner": "recovery_planner_version",
    "compliance-engine": "compliance_engine_version",
    "scenario-interpreter": "interpreter_derivation_version",
}


def owner_version(versions: VersionSet, owner: str) -> str:
    """The run's recorded version for a rule owner; every owner's rules must carry exactly this version.

    A rule pack's version is the `rule_pack_version` of the pack the run records (C-09); a pack the
    run does not record has no version, so its rules cannot be registered.
    """
    if owner.startswith("rule-pack:"):
        pack_id, _, version = owner.removeprefix("rule-pack:").partition("@")
        recorded = [p.rule_pack_version for p in versions.rule_packs if p.rule_pack_id == pack_id]
        if recorded != [version]:
            raise ValueError(f"the run does not record rule pack {pack_id!r} at version {version!r} exactly once")
        return version
    return str(getattr(versions, _OWNER_FIELDS[owner]))


def is_rule_pack(owner: str) -> bool:
    return owner.startswith("rule-pack:")


class RuleTable(ContractModel):
    """The rule IDs one owner versions, and their version (REG-1)."""

    owner: RuleOwner | RulePackOwner
    version: Annotated[str, Field(min_length=1, pattern=r"\S")]
    rule_ids: Annotated[list[Annotated[str, Field(min_length=1, pattern=r"\S")]], Field(min_length=1)]
