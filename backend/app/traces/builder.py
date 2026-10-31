"""Calculation traces (FR-TRC-01 to FR-TRC-04; AGENT_CONTRACTS.md §10.4; Technical Design §3.11).

`build_trace` turns trace mappers' drafts into one run's `TraceEntry` list
(L-2: `Run.trace` is the only trace collection). Its checks, in draft order:

1. the rule is registered and the draft carries the registered version (REG-1);
2. the output pointer is new, and so is its pointer-derived trace ID (T-1);
3. every `run_output` input names `trace_id_for(path)` and an output produced by
   an earlier draft, so forward, self, and cyclic references cannot be built;
4. inputs are sorted by (kind, id, path) in code-point order, without duplicates;
5. the source is propagated over the inputs' sources (C-10): a `run_output`
   input has its producer's source, `config` inputs are excluded, every other
   input's source comes from `input_sources` and is never assumed; an empty set
   fails closed (D-E2 open).

`traced_value`, `echo_value`, and `placeholder_value` build the three kinds of
`TracedValue` a run output can hold (T-2, T-3, T-4b). Aliases are copies of a
traced value and need no helper. Output references are RFC 6901 JSON Pointers (P-07).
"""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from app.models.common import Basis, Source
from app.models.provenance import InputRef, IntegerJsonValue, NullMeaning, SupportingInput, TracedValue, propagate_source
from app.models.traces import (
    ECHO_KINDS,
    TraceDraft,
    TraceEntry,
    echo_from,
    placeholder_from,
    trace_id_for,
    traced_from_entry,
)
from app.traces.registry import RuleVersionRegistry

class TraceBuildError(ValueError):
    """The drafts cannot form one run's trace. A contract violation: the run fails closed."""


@dataclass(frozen=True)
class Trace:
    entries: tuple[TraceEntry, ...]  # draft order, which is a topological order
    _by_ref: Mapping[str, TraceEntry] = field(repr=False, compare=False)

    def entry(self, output_ref: str) -> TraceEntry:
        try:
            return self._by_ref[output_ref]
        except KeyError:
            raise TraceBuildError(f"no trace entry produces {output_ref!r}") from None

    def produces(self, output_ref: str) -> bool:
        return output_ref in self._by_ref

    @property
    def by_output_ref(self) -> Mapping[str, TraceEntry]:
        return MappingProxyType(self._by_ref)


def _input_key(item: SupportingInput) -> tuple[str, str, str]:
    return (item.ref.kind, item.ref.id, item.ref.path or "")


def _sources(
    inputs: Sequence[SupportingInput], produced: Mapping[str, TraceEntry],
    input_sources: Mapping[tuple[str, str], Source], where: str,
) -> list[Source]:
    sources = []
    for item in inputs:
        ref = item.ref
        if ref.kind == "config":
            continue  # configuration is excluded from propagation (C-10)
        if ref.kind == "run_output":
            assert ref.path is not None  # InputRef guarantees it
            if ref.id != trace_id_for(ref.path):
                raise TraceBuildError(f"{where}: run_output id {ref.id!r} is not the trace ID of {ref.path!r}")
            producer = produced.get(ref.path)
            if producer is None:
                raise TraceBuildError(f"{where}: {ref.path!r} is not produced by an earlier draft")
            sources.append(producer.source)
        else:
            source = input_sources.get((ref.kind, ref.id))
            if source is None:
                raise TraceBuildError(f"{where}: no source is known for {ref.kind} {ref.id!r}")
            sources.append(source)
    return sources


def _propagate(sources: Sequence[Source], where: str) -> Source:
    try:
        return propagate_source(sources)
    except ValueError as exc:
        raise TraceBuildError(f"{where}: {exc}") from exc


def build_trace(
    drafts: Sequence[TraceDraft], *, rule_versions: RuleVersionRegistry,
    input_sources: Mapping[tuple[str, str], Source],
) -> Trace:
    """`input_sources` maps (kind, id) of every fact, quote, profile, and evidence input to its record's source."""
    produced: dict[str, TraceEntry] = {}
    trace_ids: dict[str, str] = {}
    for index, draft in enumerate(drafts):
        where = f"draft {index} ({draft.output_ref})"
        registered = rule_versions.version_of(draft.rule_id)
        if registered is None:
            raise TraceBuildError(f"{where}: rule {draft.rule_id!r} is not registered")
        if draft.rule_version != registered:
            raise TraceBuildError(f"{where}: rule {draft.rule_id!r} has version {registered!r}, not {draft.rule_version!r}")
        if draft.output_ref in produced:
            raise TraceBuildError(f"{where}: output is already produced by an earlier draft")
        trace_id = trace_id_for(draft.output_ref)
        if trace_id in trace_ids:
            raise TraceBuildError(f"{where}: trace ID collides with the one for {trace_ids[trace_id]!r}")
        inputs = sorted(draft.inputs, key=_input_key)
        keys = [_input_key(item) for item in inputs]
        if len(keys) != len(set(keys)):
            raise TraceBuildError(f"{where}: an input is listed more than once")
        source = _propagate(_sources(inputs, produced, input_sources, where), where)
        produced[draft.output_ref] = TraceEntry(
            trace_id=trace_id, source=source, output_ref=draft.output_ref, rule_id=draft.rule_id,
            rule_version=draft.rule_version, inputs=inputs, intermediate_values=draft.intermediate_values,
        )
        trace_ids[trace_id] = draft.output_ref
    return Trace(tuple(produced.values()), dict(produced))


def _basis_summary(inputs: Sequence[SupportingInput]) -> dict[Basis, int]:
    return dict(Counter(item.basis for item in inputs))


def traced_value(
    trace: Trace, output_ref: str, value: Any, *, unit: str | None, basis: Basis,
    null_meaning: NullMeaning | None = None, unknown_reason: str | None = None,
) -> "TracedValue[Any]":
    """The value at a traced position: its entry's ID, source, and inputs, and their basis summary (FR-TRC-03)."""
    return traced_from_entry(trace.entry(output_ref), value, unit=unit, basis=basis, null_meaning=null_meaning,
                             unknown_reason=unknown_reason)


def echo_value(
    ref: InputRef, *, value: IntegerJsonValue, unit: str | None, basis: Basis, source: Source,
    unknown_reason: str | None = None,
) -> "TracedValue[Any]":
    """A direct input echo (T-3): the input's own value, basis, and source; no trace entry is invented."""
    try:
        return echo_from(ref, value=value, unit=unit, basis=basis, source=source, unknown_reason=unknown_reason)
    except ValueError as exc:
        raise TraceBuildError(str(exc)) from exc


def placeholder_value(
    trace: Trace, *, unit: str | None, cause: Sequence[SupportingInput],
    input_sources: Mapping[tuple[str, str], Source], unknown_reason: str | None = None,
) -> "TracedValue[Any]":
    """A value that was never computed (T-4b): unknown with `unknown_reason`, else not applicable.

    `cause` lists the inputs that prevented the computation; a placeholder is never a
    run_output target, so a later rule that needs it references this cause instead.
    """
    where = "placeholder"
    if not cause:
        raise TraceBuildError(f"{where}: no cause is given, and none is invented (D-E2 open)")
    source = _propagate(_sources(list(cause), trace._by_ref, input_sources, where), where)
    return placeholder_from(list(cause), source=source, unit=unit, unknown_reason=unknown_reason)


@dataclass(frozen=True)
class _CoverageGap:
    output_ref: str
    trace_id: str | None  # None: the output carries no trace reference
    reason: str


def validate_trace_coverage(
    output_trace_ids: Mapping[str, str | None], trace_entry_ids: Collection[str]
) -> list[_CoverageGap]:
    """FR-TRC-04: every output has a trace entry. An empty result means the run's traces are complete.

    `output_trace_ids` maps each run output to the trace ID it carries. Gaps are
    returned in output-reference order so the result is deterministic.
    """
    known = set(trace_entry_ids)
    gaps = []
    for output_ref in sorted(output_trace_ids):
        trace_id = output_trace_ids[output_ref]
        if trace_id is None:
            gaps.append(_CoverageGap(output_ref, None, "output has no trace entry"))
        elif trace_id not in known:
            gaps.append(_CoverageGap(output_ref, trace_id, f"trace entry {trace_id!r} does not exist"))
    return gaps
