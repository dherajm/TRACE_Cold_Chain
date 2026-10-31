"""Calculation trace entries (AGENT_CONTRACTS.md §10.4; FR-TRC-01; C-10, C-08, T-1 resolved).

`source` is propagated from `inputs` (spec §7.1). It cannot be recomputed here,
because `SupportingInput` refers to its input records rather than copying their
source; `app.traces.builder.build_trace` computes it with `propagate_source`.
Run-output references between entries are resolved in `app.traces.closure`.

Trace IDs are derived from the entry's output pointer (T-1, TID-1): unique within
one run's trace, identical across runs for the same output. A `run_output`
reference names its producer by `trace_id_for(path)`.
"""

import hashlib
from collections import Counter
from collections.abc import Iterable
from typing import Annotated, Any, Self

from pydantic import Field, model_validator

from app.models.common import Basis, ContractModel, JsonPointer, Source, TraceId, json_pointer
from app.models.provenance import (
    InputRef,
    InputValue,
    IntegerJsonValue,
    NullMeaning,
    SupportingInput,
    TracedValue,
    reject_workflow_source,
)

NonEmptyStr = Annotated[str, Field(min_length=1, pattern=r"\S")]

TRACE_ID_PREFIX = "rt-"


def trace_id_for(output_ref: str) -> str:
    """The trace ID of the entry producing `output_ref`: "rt-" + the first 32 hex digits of its SHA-256."""
    return TRACE_ID_PREFIX + hashlib.sha256(output_ref.encode("utf-8")).hexdigest()[:32]


def run_output_input(output_ref: str, *, basis: Basis, value: IntegerJsonValue, rule_ids: list[str]) -> SupportingInput:
    """A supporting input that reads another output of the same run (D-F)."""
    return SupportingInput(
        ref=InputRef(kind="run_output", id=trace_id_for(output_ref), path=output_ref),
        basis=basis, value=value, rule_ids=rule_ids,
    )


class TraceEntry(ContractModel):
    trace_id: TraceId
    source: Source
    output_ref: JsonPointer  # RFC 6901 pointer into the run's outputs (P-07)
    rule_id: NonEmptyStr  # TT-, TC-, TQ-, CLK-, REC-RANK-, REC-SELECT-, CMP-AGG-, or GDP- rule
    rule_version: NonEmptyStr
    inputs: list[SupportingInput]
    intermediate_values: dict[str, IntegerJsonValue]

    @model_validator(mode="after")
    def _check_entry(self) -> Self:
        reject_workflow_source(self.source)
        if self.trace_id != trace_id_for(self.output_ref):
            raise ValueError("trace_id must be trace_id_for(output_ref) (T-1)")
        return self


class TraceDraft(ContractModel):
    """What a trace mapper returns: a trace entry before `build_trace` assigns its ID and source.

    `output_ref` is the absolute RunOutputs pointer; the mapper's caller supplies the prefix,
    so engines never depend on the run-output layout.
    """

    output_ref: JsonPointer
    rule_id: NonEmptyStr
    rule_version: NonEmptyStr
    inputs: list[SupportingInput]
    intermediate_values: dict[str, IntegerJsonValue]


def traced_from_entry(
    entry: TraceEntry, value: Any, *, unit: str | None, basis: Basis,
    null_meaning: NullMeaning | None = None, unknown_reason: str | None = None,
) -> "TracedValue[Any]":
    """The value at a traced position: its entry's ID, source, and inputs, and their basis summary (FR-TRC-03)."""
    return TracedValue(
        value=value, null_meaning=null_meaning, unit=unit, basis=basis, source=entry.source,
        supporting_inputs=list(entry.inputs), basis_summary=dict(Counter(item.basis for item in entry.inputs)),
        trace_id=entry.trace_id, unknown_reason=unknown_reason,
    )


ECHO_KINDS = ("fact", "quote", "profile_parameter", "evidence")  # a direct input echo reads a record, never a run output


def echo_from(
    ref: InputRef, *, value: IntegerJsonValue, unit: str | None, basis: Basis, source: Source,
    unknown_reason: str | None = None,
) -> "TracedValue[Any]":
    """A direct input echo (T-3): the input's own value, basis, and source; no trace entry is invented."""
    if ref.kind not in ECHO_KINDS:
        raise ValueError(f"an echo reads a record ({', '.join(ECHO_KINDS)}), not a {ref.kind}")
    unknown = basis == Basis.UNKNOWN or value == "unknown"
    item = SupportingInput(ref=ref, basis=basis, value="unknown" if unknown else value, rule_ids=[])
    return TracedValue(
        value=None if unknown else value, null_meaning=None, unit=unit, basis=Basis.UNKNOWN if unknown else basis,
        source=source, supporting_inputs=[item], basis_summary={basis: 1}, trace_id=None,
        unknown_reason=(unknown_reason or "the input is unknown") if unknown else None,
    )


def placeholder_from(
    cause: list[SupportingInput], *, source: Source, unit: str | None, unknown_reason: str | None = None,
) -> "TracedValue[Any]":
    """A value never computed (T-4b): unknown with `unknown_reason`, else not applicable; it names its cause.

    `source` is the source propagated over the cause; with no cause none is invented (D-E2 open).
    """
    if not cause:
        raise ValueError("a placeholder names its cause; none is invented (D-E2 open)")
    inputs = sorted(cause, key=lambda item: (item.ref.kind, item.ref.id, item.ref.path or ""))
    unknown = unknown_reason is not None
    return TracedValue(
        value=None, null_meaning=None if unknown else "not_applicable", unit=unit,
        basis=Basis.UNKNOWN if unknown else Basis.DERIVED, source=source, supporting_inputs=inputs,
        basis_summary=dict(Counter(item.basis for item in inputs)), trace_id=None, unknown_reason=unknown_reason,
    )


def value_of(value: "InputValue[Any]") -> Any:
    """An input value's JSON form ("unknown", a number, or an object such as Money)."""
    return value.model_dump(mode="json")["value"]


class Inputs:
    """An ordered, de-duplicated list of the supporting inputs of one trace draft, for one rule.

    `field` reads a plain field of a record (anything with `ref` and `basis`) through an
    RFC 6901 path into the record (P-07); `output` reads another output of the same run.
    """

    def __init__(self, rule: str) -> None:
        self.rule = rule
        self._items: dict[tuple[str, str, str], SupportingInput] = {}

    def add(self, item: SupportingInput) -> "Inputs":
        self._items.setdefault((item.ref.kind, item.ref.id, item.ref.path or ""), item)
        return self

    def value(self, value: "InputValue[Any] | None") -> "Inputs":
        if value is not None:
            self.add(SupportingInput(ref=value.ref, basis=value.basis, value=value_of(value), rule_ids=[self.rule]))
        return self

    def field(self, record: Any, *tokens: str | int) -> "Inputs":
        path = (record.ref.path or "") + json_pointer(*(str(token) for token in tokens))  # under a list member's path
        node: Any = record.model_dump(mode="json")
        for token in tokens:
            node = node[token]
        ref = InputRef(kind=record.ref.kind, id=record.ref.id, path=path)
        return self.add(SupportingInput(ref=ref, basis=record.basis, value=node, rule_ids=[self.rule]))

    def output(self, pointer: str, value: Any, basis: Basis = Basis.DERIVED) -> "Inputs":
        return self.add(run_output_input(pointer, basis=basis, value=value, rule_ids=[self.rule]))

    def extend(self, other: Iterable[SupportingInput]) -> "Inputs":
        for item in other:
            self.add(SupportingInput(ref=item.ref, basis=item.basis, value=item.value, rule_ids=[self.rule]))
        return self

    def items(self) -> list[SupportingInput]:
        return list(self._items.values())
