"""Keyword-based scenario-type suggestion (FR-SEN-05; contracts §2.5).

The versioned table is config (P-10, Technical Design default: a list of
`{phrase, type, subtype}` with a version). The orchestrator reads the file and
passes its parsed JSON in. The table holds only the spec's examples; any
further phrase is a product decision.

A phrase matches case-insensitively as whole words. Every distinct
(type, subtype) that matches is returned, in table order, with its matched
phrases (P-13, Technical Design default); the user confirms one. A suggestion
is a routing hint, never a fact, and nothing else is read from the text.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.models.common import ScenarioSubtype, ScenarioType
from app.models.scenario import _TypeSuggestion


class KeywordTableInvalid(ValueError):
    pass


@dataclass(frozen=True)
class _KeywordEntry:
    phrase: str
    scenario_type: ScenarioType
    subtype: ScenarioSubtype | None


@dataclass(frozen=True)
class _KeywordTable:
    version: str
    entries: tuple[_KeywordEntry, ...]


def _parse_keyword_table(raw: Any) -> _KeywordTable:
    if not isinstance(raw, Mapping) or set(raw) != {"version", "entries"}:
        raise KeywordTableInvalid("a keyword table has exactly a version and entries")
    if not isinstance(raw["version"], str) or not raw["version"].strip() or not isinstance(raw["entries"], list):
        raise KeywordTableInvalid("version must be text and entries a list")
    entries = []
    for entry in raw["entries"]:
        if not isinstance(entry, Mapping) or set(entry) != {"phrase", "type", "subtype"}:
            raise KeywordTableInvalid("each entry has exactly phrase, type, and subtype")
        if not isinstance(entry["phrase"], str) or not entry["phrase"].strip():
            raise KeywordTableInvalid("a phrase must be non-empty text")
        if entry["type"] not in ScenarioType.__members__.values() or (
            entry["subtype"] is not None and entry["subtype"] not in ScenarioSubtype.__members__.values()
        ):
            raise KeywordTableInvalid(f"unknown type or subtype for phrase {entry['phrase']!r}")
        entries.append(_KeywordEntry(
            entry["phrase"].strip(), ScenarioType(entry["type"]),
            None if entry["subtype"] is None else ScenarioSubtype(entry["subtype"]),
        ))
    return _KeywordTable(raw["version"], tuple(entries))


def _pattern(phrase: str) -> re.Pattern[str]:
    words = r"\s+".join(re.escape(word) for word in phrase.split())
    return re.compile(rf"(?<!\w){words}(?!\w)", re.IGNORECASE)


def _suggest_types(description: str | None, table: _KeywordTable) -> tuple[_TypeSuggestion, ...]:
    if not description:
        return ()
    found: dict[tuple[ScenarioType, ScenarioSubtype | None], list[str]] = {}
    for entry in table.entries:
        if _pattern(entry.phrase).search(description):
            found.setdefault((entry.scenario_type, entry.subtype), []).append(entry.phrase)
    return tuple(_TypeSuggestion(type_, subtype, tuple(phrases)) for (type_, subtype), phrases in found.items())
