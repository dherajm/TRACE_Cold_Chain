"""Rule-version registry (REG-1; owner decision 2026-10-31).

Built once per run from the engines' code-constant `RuleTable`s and checked
against the run's `VersionSet`. Never built from request content, environment
variables, or LLM output. Each rule ID has exactly one owner, and each owner's
version equals the version the run records for it. GDP rules join the registry
through the selected rule pack, versioned by its `rule_pack_version` (C-09).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from app.models.versions import RuleTable, VersionSet, is_rule_pack, owner_version


class RuleRegistryError(ValueError):
    """The rule tables are ambiguous or disagree with the run's versions."""


@dataclass(frozen=True)
class RuleVersionRegistry:
    versions: Mapping[str, str]  # rule ID -> rule version
    owners: Mapping[str, str]  # rule ID -> owner

    def version_of(self, rule_id: str) -> str | None:
        return self.versions.get(rule_id)


def compose_rule_versions(tables: Sequence[RuleTable], *, versions: VersionSet) -> RuleVersionRegistry:
    rule_versions: dict[str, str] = {}
    owners: dict[str, str] = {}
    errors: list[str] = []
    seen_owners: set[str] = set()
    if sum(is_rule_pack(table.owner) for table in tables) > 1:
        errors.append("more than one rule pack is selected; a run selects exactly one (REG-1)")
    for table in tables:
        if table.owner in seen_owners:
            errors.append(f"owner {table.owner!r} has more than one rule table")
        seen_owners.add(table.owner)
        try:
            expected = owner_version(versions, table.owner)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if table.version != expected:
            errors.append(f"owner {table.owner!r} declares version {table.version!r}, but the run records {expected!r}")
        for rule_id in table.rule_ids:
            if rule_id in owners:
                errors.append(f"rule {rule_id!r} is owned by both {owners[rule_id]!r} and {table.owner!r}")
                continue
            owners[rule_id] = table.owner
            rule_versions[rule_id] = table.version
    if errors:
        raise RuleRegistryError("; ".join(sorted(set(errors))))
    return RuleVersionRegistry(MappingProxyType(rule_versions), MappingProxyType(owners))
