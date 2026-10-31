"""Derivation traces: one `SEN-DER-01` entry per active derived fact (FR-SEN-11, FR-TRC-01; owner decision 2026-10-31).

A derived fact's value is a calculated output, so it is traced like every other
one. Its entry sits at `<prefix>/<input name>` (in RunOutputs, `/derived_inputs/<name>`;
one active derived fact per name), reads each parent by its fact reference with
the parent's basis and value, and records the schema formula, the operand names,
and the fact ID as intermediate values. A parent that is itself derived is read
through its own entry (a `run_output` reference), so the closure of any claim on
the value reaches every upstream entry and every direct-input fact.

Only derived facts get an entry: user-entered and adapter facts are direct
inputs, echoed by their fact reference (T-3, AC-1). LLM-proposed and
key-value-parsed facts stay outside (P-50).

The drafts are checked before they are made, and nothing is guessed: a missing,
superseded, or non-integer parent, a value that is not the sum of its parents,
supporting inputs that do not list exactly the parents, two active derived facts
with one name, or a cycle raises `DerivationTraceError`.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.interpreter.rules import INTERPRETER_DERIVATION_VERSION, SEN_DER_01
from app.models.common import Basis, ExtractionMethod, Source, json_pointer
from app.models.facts import Fact
from app.models.provenance import InputRef, SupportingInput, TracedValue
from app.models.traces import TraceDraft, TraceEntry, run_output_input, traced_from_entry


class DerivationTraceError(ValueError):
    """A derived fact's provenance is missing, inconsistent, or cyclic; no trace is made for it."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _active_derived(facts: Sequence[Fact]) -> dict[str, Fact]:
    by_name: dict[str, Fact] = {}
    for fact in facts:
        derived = fact.extraction_method == ExtractionMethod.DERIVED
        if derived != (fact.basis == Basis.DERIVED):
            raise DerivationTraceError(
                f"fact {fact.fact_id!r}: a derived fact has extraction method and basis 'derived', or neither")
        if derived and fact.superseded_by is None:
            if fact.name in by_name:
                raise DerivationTraceError(f"two active derived facts are named {fact.name!r}")
            by_name[fact.name] = fact
    return by_name


def derivation_trace_drafts(facts: Sequence[Fact], *, prefix: str) -> list[TraceDraft]:
    """Drafts for every active derived fact of `facts` (all of the scenario's facts), parents first."""
    by_id = {fact.fact_id: fact for fact in facts}
    if len(by_id) != len(facts):
        raise DerivationTraceError("fact IDs are not unique")
    derived = _active_derived(facts)
    drafts: list[TraceDraft] = []
    state: dict[str, str] = {}  # "visiting" while on the current path, then "done"

    def visit(fact: Fact) -> None:
        if state.get(fact.fact_id) == "done":
            return
        if state.get(fact.fact_id) == "visiting":
            raise DerivationTraceError(f"derivation cycle through fact {fact.fact_id!r}")
        state[fact.fact_id] = "visiting"
        parents = []
        for parent_id in fact.derived_from:
            parent = by_id.get(parent_id)
            if parent is None:
                raise DerivationTraceError(f"derived fact {fact.fact_id!r} refers to missing fact {parent_id!r}")
            if parent.superseded_by is not None:
                raise DerivationTraceError(f"derived fact {fact.fact_id!r} refers to superseded fact {parent_id!r}")
            if not _is_int(parent.value):
                raise DerivationTraceError(f"parent {parent_id!r} of {fact.fact_id!r} is not an integer")
            if parent.extraction_method == ExtractionMethod.DERIVED:
                visit(parent)
            parents.append(parent)
        _check_derivation(fact, parents)
        drafts.append(TraceDraft(
            output_ref=prefix + json_pointer(fact.name), rule_id=SEN_DER_01, rule_version=INTERPRETER_DERIVATION_VERSION,
            inputs=[_parent_input(parent, prefix) for parent in parents],
            intermediate_values={"fact_id": fact.fact_id, "operands": [p.name for p in parents],
                                 "derivation": " + ".join(p.name for p in parents)},
        ))
        state[fact.fact_id] = "done"

    for name in sorted(derived):
        visit(derived[name])
    return drafts


def _check_derivation(fact: Fact, parents: Sequence[Fact]) -> None:
    if len(parents) < 2:
        raise DerivationTraceError(f"derived fact {fact.fact_id!r} needs at least two operands")
    if len({p.fact_id for p in parents}) != len(parents):
        raise DerivationTraceError(f"derived fact {fact.fact_id!r} lists a parent more than once")
    if not _is_int(fact.value) or fact.value != sum(p.value for p in parents):
        raise DerivationTraceError(f"derived fact {fact.fact_id!r} is not the sum of its parents")
    expected = [(p.fact_id, p.basis, p.value) for p in parents]
    given = [(item.ref.id, item.basis, item.value) for item in fact.supporting_inputs
             if item.ref.kind == "fact" and item.ref.path is None and item.rule_ids == [SEN_DER_01]]
    if given != expected or len(fact.supporting_inputs) != len(parents):
        raise DerivationTraceError(
            f"derived fact {fact.fact_id!r}: its supporting inputs must list exactly its parents, with their "
            f"bases and values, under {SEN_DER_01}")


def _parent_input(parent: Fact, prefix: str) -> SupportingInput:
    if parent.extraction_method == ExtractionMethod.DERIVED:  # read through its own derivation entry
        return run_output_input(prefix + json_pointer(parent.name), basis=Basis.DERIVED, value=parent.value,
                                rule_ids=[SEN_DER_01])
    return SupportingInput(ref=InputRef(kind="fact", id=parent.fact_id, path=None), basis=parent.basis,
                           value=parent.value, rule_ids=[SEN_DER_01])


def derivation_input_sources(facts: Sequence[Fact]) -> dict[tuple[str, str], Source]:
    """The source of every fact a derivation entry may read, for `build_trace`."""
    return {("fact", fact.fact_id): fact.source for fact in facts}


def derived_inputs(facts: Sequence[Fact], entries: Mapping[str, TraceEntry], *, prefix: str) -> dict[str, "TracedValue[Any]"]:
    """RunOutputs `derived_inputs`: each active derived fact's value at its traced position, keyed by name."""
    values: dict[str, TracedValue[Any]] = {}
    for name, fact in sorted(_active_derived(facts).items()):
        entry = entries.get(prefix + json_pointer(name))
        if entry is None or entry.rule_id != SEN_DER_01 or entry.intermediate_values.get("fact_id") != fact.fact_id:
            raise DerivationTraceError(f"derived fact {fact.fact_id!r} has no {SEN_DER_01} trace entry")
        if entry.source != fact.source:
            raise DerivationTraceError(f"derived fact {fact.fact_id!r} has source {fact.source}, its entry {entry.source}")
        values[name] = traced_from_entry(entry, fact.value, unit=fact.unit, basis=Basis.DERIVED)
    return values
