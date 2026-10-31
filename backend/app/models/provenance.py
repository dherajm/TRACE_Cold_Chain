"""Provenance-carrying values (AGENT_CONTRACTS.md §1.3; P-05 approved).

`TracedValue` separates a known value, a permitted `null` with a stated
`null_meaning`, and an unknown value (`basis = "unknown"` with a reason).
Which `null_meaning`s a particular output field permits is declared where that
field is defined, with `permitted_null_meanings(...)`.
"""

import re
from collections import Counter
from collections.abc import Iterable
from typing import Annotated, Any, Generic, Literal, Self, TypeVar, get_args

from pydantic import AfterValidator, JsonValue, Strict, model_validator

from app.models.common import TRACE_ID_PATTERN, AssumptionKind, Basis, ContractModel, Id, JsonPointer, Source, TraceId

T = TypeVar("T")

NullMeaning = Literal["does_not_occur", "unbounded", "empty_horizon", "not_needed", "not_applicable"]

InputRefKind = Literal["fact", "profile_parameter", "quote", "evidence", "run_output", "config"]


def _reject_floats(value: JsonValue) -> JsonValue:
    if isinstance(value, float):
        raise ValueError("floating-point values are not allowed; use integer units")
    if isinstance(value, list):
        for item in value:
            _reject_floats(item)
    elif isinstance(value, dict):
        for item in value.values():
            _reject_floats(item)
    return value


# A JSON value without floats (CLAUDE.md §4.2, Technical Design §5.1).
IntegerJsonValue = Annotated[JsonValue, AfterValidator(_reject_floats)]


def reject_workflow_source(source: Source) -> None:
    if source == Source.TRACE_WORKFLOW:
        raise ValueError("trace_workflow is only for workflow-only records; a value always has data lineage")


def _require_supporting_inputs_if_derived(basis: Basis, supporting_inputs: list["SupportingInput"]) -> None:
    if basis == Basis.DERIVED and not supporting_inputs:
        raise ValueError("supporting_inputs must be non-empty when basis is 'derived'")


class InputRef(ContractModel):
    kind: InputRefKind
    id: Id
    path: JsonPointer | None  # RFC 6901 pointer into the referenced record (P-07)

    @model_validator(mode="after")
    def _run_output_needs_path(self) -> Self:
        # D-F: `id` is the producing trace entry's trace_id; `path` must equal its output_ref.
        if self.kind == "run_output":
            if self.path is None:
                raise ValueError("a run_output reference needs the producing entry's output_ref as its path")
            if not re.fullmatch(TRACE_ID_PATTERN, self.id):
                raise ValueError("a run_output reference's id must be a trace ID ('rt-' and 32 hex digits; TID-1)")
        return self


class SupportingInput(ContractModel):
    """A reference plus a snapshot of the value and basis read at calculation time.

    It has no `source`: the referenced record's source is fixed at creation and
    resolved through `ref` (owner decision, 2026-10-31).
    """

    ref: InputRef
    basis: Basis
    value: IntegerJsonValue
    rule_ids: list[str]


class TracedValue(ContractModel, Generic[T]):
    """An output value with its basis, source, and provenance."""

    value: T | None
    null_meaning: NullMeaning | None
    unit: str | None  # unit vocabulary is P-06
    basis: Basis
    source: Source
    supporting_inputs: list[SupportingInput]
    basis_summary: dict[Basis, Annotated[int, Strict()]] | None = None  # required when basis is "derived"
    trace_id: TraceId | None = None  # traced run outputs and aliases (FR-TRC-04); null for echoes and placeholders
    unknown_reason: str | None

    @model_validator(mode="after")
    def _check_provenance(self) -> Self:
        reject_workflow_source(self.source)
        if self.basis == Basis.UNKNOWN:
            if self.value is not None:
                raise ValueError("value must be null when basis is 'unknown'")
            if not self.unknown_reason or not self.unknown_reason.strip():
                raise ValueError("unknown_reason is required when basis is 'unknown'")
            if self.null_meaning is not None:
                raise ValueError("null_meaning must be null when basis is 'unknown'")
        else:
            if self.unknown_reason is not None:
                raise ValueError("unknown_reason is allowed only when basis is 'unknown'")
            if self.value is None and self.null_meaning is None:
                raise ValueError("null_meaning is required when value is null and basis is not 'unknown'")
            if self.value is not None and self.null_meaning is not None:
                raise ValueError("null_meaning must be null when value is not null")

        _require_supporting_inputs_if_derived(self.basis, self.supporting_inputs)
        if self.basis == Basis.DERIVED and self.basis_summary is None:
            raise ValueError("basis_summary is required when basis is 'derived'")
        if self.basis_summary is not None:
            counts = dict(Counter(item.basis for item in self.supporting_inputs))
            if dict(self.basis_summary) != counts:
                raise ValueError("basis_summary must equal the counts of bases among supporting_inputs")
        return self


def propagate_source(contributing_sources: Iterable[Source | str]) -> Source:
    """Propagated source of a TRACE-computed result (spec §7.1; C-10 resolved 2026-10-31).

    Pass the sources of the result's supporting inputs: every data value its
    rules read, excluding configuration. `simulated` if any is simulated;
    `user_input` if all are user input. Fails closed with ValueError for an
    empty set (no source is ever invented; D-E2 is open until the M8 analyzer
    paths are inspected), for SAP sources (precedence undecided), and for
    `trace_workflow`, which is never a data input.
    """
    sources = {Source(source) for source in contributing_sources}
    if not sources:
        raise ValueError("no contributing inputs: the source cannot be determined, and none is invented (D-E2 open)")
    if Source.TRACE_WORKFLOW in sources:
        raise ValueError("trace_workflow records are never data inputs")
    undecided = sources - {Source.SIMULATED, Source.USER_INPUT}
    if undecided:
        raise ValueError(f"source precedence for {sorted(undecided)} is not decided")
    return Source.SIMULATED if Source.SIMULATED in sources else Source.USER_INPUT


def permitted_null_meanings(*meanings: NullMeaning) -> AfterValidator:
    """Restrict which `null_meaning`s a TracedValue field accepts (contracts §1.3 table).

    With no meanings, the field may never be null unless its basis is "unknown".
    """
    allowed = frozenset(meanings)
    invalid = allowed - set(get_args(NullMeaning))
    if invalid:
        raise ValueError(f"unknown null_meaning(s): {sorted(invalid)}")

    def check(traced: Any) -> Any:
        if traced.null_meaning is not None and traced.null_meaning not in allowed:
            permitted = ", ".join(sorted(allowed)) or "none"
            raise ValueError(f"null_meaning '{traced.null_meaning}' is not permitted here (permitted: {permitted})")
        return traced

    return AfterValidator(check)


class InputValue(ContractModel, Generic[T]):
    """An input to a pure component, with its basis, source, and origin."""

    # "unknown" is allowed only where spec §7.6 permits an unknown input; the
    # consuming model or boundary enforces which inputs those are.
    value: T | Literal["unknown"]
    basis: Basis
    source: Source
    ref: InputRef
    supporting_inputs: list[SupportingInput]
    assumption_kind: AssumptionKind | None
    rationale: str | None
    evidence_ids: list[Id]

    @model_validator(mode="after")
    def _check_provenance(self) -> Self:
        reject_workflow_source(self.source)
        _require_supporting_inputs_if_derived(self.basis, self.supporting_inputs)
        if self.basis == Basis.ASSUMPTION:
            if self.assumption_kind is None:
                raise ValueError("assumption_kind is required when basis is 'assumption'")
            if self.assumption_kind == AssumptionKind.USER and (not self.rationale or not self.rationale.strip()):
                raise ValueError("rationale is required for a user assumption")
        return self
