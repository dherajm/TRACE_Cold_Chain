"""`changed_outputs` (FR-WS-09; contracts §8.3; AC-29; owner decision 2026-11-01; M8 batch 8E).

The run-output positions whose value differs from the variant's previous run,
as RFC 6901 pointers (P-07), sorted by code point. Positions are those of the
catalogue (`app.models.output_layout.POSITIONS`): a traced value is compared on
its value, null meaning, and unit; a rule result on whether it passed; a plain
position on its value. Provenance-only differences (trace IDs, sources,
supporting inputs, basis summaries, reason texts) are not changes. A rank
position covers "the ranking"; "/dossier_version" is listed when the dossier
changed. A position present in only one run is a change. The first run of a
variant lists every position.
"""

from collections.abc import Mapping
from typing import Any

from app.models.output_layout import POSITIONS, expand
from app.models.run_outputs import RunOutputs

DOSSIER_VERSION = "/dossier_version"


def _comparable(value: Any) -> Any:
    if isinstance(value, Mapping):
        if "trace_id" in value and "supporting_inputs" in value:  # a TracedValue
            return (value.get("value"), value.get("null_meaning"), value.get("unit"))
        if "passed" in value and "reason" in value:  # a rule result
            return value["passed"]
        if "supporting_inputs" in value:  # an InputValue
            return value.get("value")
    return value


def _positions(outputs: RunOutputs) -> dict[str, Any]:
    document = outputs.model_dump(mode="json")
    found: dict[str, Any] = {}
    for spec in POSITIONS:
        for pointer, value, _ in expand(document, spec.template):
            found[pointer] = _comparable(value)
    return found


def compute_changed_outputs(previous: RunOutputs | None, new: RunOutputs, previous_version: str | None,
                            new_version: str) -> list[str]:
    after = _positions(new)
    if previous is None:
        return sorted([*after, DOSSIER_VERSION])
    before = _positions(previous)
    changed = {p for p in set(before) | set(after) if before.get(p, KeyError) != after.get(p, KeyError)}
    if previous_version != new_version:
        changed.add(DOSSIER_VERSION)
    return sorted(changed)
