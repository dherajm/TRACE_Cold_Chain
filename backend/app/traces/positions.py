"""Run-trace validation against the RunOutputs position catalogue (FR-TRC-04; T-2, T-3, T-4, T-4b, AC-1).

`validate_run_trace` checks the JSON form of a run's outputs against its trace:

- a traced position has the entry whose output_ref it is, with an allowed rule;
  a traced `TracedValue` carries that entry's trace ID, source, and inputs;
- an alias carries its target's trace ID and equals the target exactly (one hop);
- an echo has no trace ID and exactly one record input, with no rule, whose
  basis and value it repeats;
- an intermediate value equals the named intermediate value of its entry;
- a placeholder has no trace ID, is unknown or not applicable, and lists its cause;
- every trace entry produces a catalogued traced position.

An empty result means the run's outputs and trace agree. Gaps are sorted, so the
result is deterministic.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.models.common import parse_json_pointer
from app.models.output_layout import POSITIONS, PositionSpec, expand, fill, get_at
from app.models.traces import TraceEntry
from app.traces.builder import ECHO_KINDS, Trace


@dataclass(frozen=True, order=True)
class PositionGap:
    output_ref: str
    reason: str


def _rule_ok(spec: PositionSpec, entry: TraceEntry, bindings: Mapping[str, str]) -> bool:
    if spec.rule_binding is not None and entry.rule_id != bindings[spec.rule_binding]:
        return False
    return not spec.rule_ids or entry.rule_id in spec.rule_ids


def _check_traced(spec: PositionSpec, pointer: str, value: Any, entry: TraceEntry, bindings: Mapping[str, str]) -> list[str]:
    problems = []
    if "traced" not in spec.kinds:
        problems.append("a trace entry produces a position that is never traced")
    if not _rule_ok(spec, entry, bindings):
        problems.append(f"rule {entry.rule_id!r} does not produce this position")
    if spec.envelope == "traced_value" and isinstance(value, Mapping):
        if value.get("trace_id") != entry.trace_id:
            problems.append("the value does not carry its entry's trace ID")
        if value.get("source") != entry.source.value:
            problems.append("the value's source differs from its entry's")
        if value.get("supporting_inputs") != [item.model_dump(mode="json") for item in entry.inputs]:
            problems.append("the value's supporting inputs differ from its entry's inputs")
    return problems


def _check_alias(spec: PositionSpec, document: Mapping[str, Any], value: Any, bindings: Mapping[str, str],
                 trace: Trace, trace_id: str | None) -> list[str]:
    target = spec.alias(document, bindings) if spec.alias is not None else None
    if "alias" not in spec.kinds or target is None:
        return ["the value is not traced here and is not an alias"]
    if not trace.produces(target):
        return [f"alias target {target!r} is not a traced position"]
    if trace_id is not None and trace.entry(target).trace_id != trace_id:
        return [f"the alias does not carry the trace ID of {target!r}"]
    if get_at(document, parse_json_pointer(target)) != value:
        return [f"the alias differs from {target!r}"]
    return []


def _check_untraced_value(spec: PositionSpec, value: Mapping[str, Any], trace: Trace) -> list[str]:
    inputs = value.get("supporting_inputs") or []
    if value.get("basis") == "unknown" or value.get("null_meaning") == "not_applicable":
        if "placeholder" not in spec.kinds:
            return ["a value that was not computed is not allowed here"]
        if not inputs:
            return ["a placeholder must list its cause (D-E2)"]
        for item in inputs:
            ref = item.get("ref", {})
            if ref.get("kind") == "run_output" and not trace.produces(ref.get("path", "")):
                return [f"the placeholder's cause {ref.get('path')!r} is not a traced position"]
        return []
    if "echo" not in spec.kinds:
        return ["the value has no trace entry"]
    if len(inputs) != 1:
        return ["an echo has exactly one input"]
    (item,) = inputs
    if item.get("ref", {}).get("kind") not in ECHO_KINDS or item.get("rule_ids") != []:
        return ["an echo reads one record input and applies no rule"]
    if item.get("basis") != value.get("basis") or item.get("value") != value.get("value"):
        return ["an echo repeats its input's basis and value"]
    return []


def _check(spec: PositionSpec, document: Mapping[str, Any], pointer: str, value: Any,
           bindings: Mapping[str, str], trace: Trace) -> list[str]:
    entry = trace.entry(pointer) if trace.produces(pointer) else None
    if entry is not None:
        return _check_traced(spec, pointer, value, entry, bindings)
    if value is None and spec.null_untraced:
        return []
    if spec.envelope == "input_value":
        ref = value.get("ref", {}) if isinstance(value, Mapping) else {}
        return [] if ref.get("kind") in ECHO_KINDS else ["an input echo must reference a record"]
    if spec.envelope == "traced_value":
        if not isinstance(value, Mapping) or "trace_id" not in value:
            return ["the position must hold a TracedValue"]
        if value["trace_id"] is not None:
            return _check_alias(spec, document, value, bindings, trace, value["trace_id"])
        return _check_untraced_value(spec, value, trace)
    if spec.traced_when is not None and not spec.traced_when(document, bindings):
        return []  # metadata in this case
    if "alias" in spec.kinds:
        return _check_alias(spec, document, value, bindings, trace, None)
    if spec.intermediate is not None:
        entry_template, key = spec.intermediate
        source = fill(entry_template, bindings)
        if not trace.produces(source):
            return [f"the entry holding this intermediate value, {source!r}, does not exist"]
        if trace.entry(source).intermediate_values.get(key) != value:
            return [f"the value differs from intermediate value {key!r} of {source!r}"]
        return []
    return ["no trace entry produces this position"]


def validate_run_trace(outputs: Mapping[str, Any], trace: Trace) -> list[PositionGap]:
    """`outputs` is the RunOutputs JSON (`model_dump(mode="json")`); `trace` is the same run's trace."""
    gaps: set[PositionGap] = set()
    traced_positions: set[str] = set()
    for spec in POSITIONS:
        for pointer, value, bindings in expand(outputs, spec.template):
            problems = _check(spec, outputs, pointer, value, bindings, trace)
            gaps.update(PositionGap(pointer, problem) for problem in problems)
            if trace.produces(pointer) and "traced" in spec.kinds:
                traced_positions.add(pointer)
    for entry in trace.entries:
        if entry.output_ref not in traced_positions:
            gaps.add(PositionGap(entry.output_ref, "the trace entry does not produce a catalogued traced position"))
    return sorted(gaps)
