"""Complete transitive reference closure for a dossier claim (D-F; AGENT_CONTRACTS.md §10.4 rules 4-5).

A `run_output` reference names the producing trace entry by `trace_id`; its
`path` must equal that entry's `output_ref`. Starting from a claim's value
trace and its supporting inputs, every reachable trace entry is followed
transitively, collecting trace IDs and every fact, evidence, and quote ID among
their inputs. Lists are sorted by Unicode code point. A missing entry, a path
mismatch, a duplicate trace ID, or a cycle is an error; errors are returned in
sorted order, never raised.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.models.dossier import ClaimReferences
from app.models.provenance import SupportingInput
from app.models.traces import TraceEntry

_DIRECT_KINDS = ("fact", "evidence", "quote")


@dataclass(frozen=True)
class ReferenceClosure:
    references: ClaimReferences | None  # None when there are errors
    errors: tuple[str, ...]


def resolve_reference_closure(
    *, value_trace_id: str | None, inputs: Sequence[SupportingInput], entries: Sequence[TraceEntry]
) -> ReferenceClosure:
    errors: set[str] = set()
    by_id: dict[str, TraceEntry] = {}
    for entry in entries:
        if entry.trace_id in by_id:
            errors.add(f"duplicate trace entry {entry.trace_id!r}")
        by_id[entry.trace_id] = entry

    found: dict[str, set[str]] = {kind: set() for kind in _DIRECT_KINDS}
    traces: set[str] = set()
    state: dict[str, str] = {}  # "visiting" while on the current path, then "done"

    def collect(items: Sequence[SupportingInput], origin: str) -> None:
        for item in items:
            if item.ref.kind in found:
                found[item.ref.kind].add(item.ref.id)
            elif item.ref.kind == "run_output":
                visit(item.ref.id, item.ref.path, origin)

    def visit(trace_id: str, expected_output_ref: str | None, origin: str) -> None:
        entry = by_id.get(trace_id)
        if entry is None:
            errors.add(f"{origin}: trace entry {trace_id!r} does not exist")
            return
        if expected_output_ref is not None and entry.output_ref != expected_output_ref:
            errors.add(
                f"{origin}: path {expected_output_ref!r} does not match trace entry {trace_id!r} "
                f"output_ref {entry.output_ref!r}"
            )
        if state.get(trace_id) == "visiting":
            errors.add(f"cycle through trace entry {trace_id!r}")
            return
        if state.get(trace_id) == "done":
            return
        state[trace_id] = "visiting"
        traces.add(trace_id)
        collect(entry.inputs, f"trace entry {trace_id!r}")
        state[trace_id] = "done"

    if value_trace_id is not None:
        visit(value_trace_id, None, "claim value")
    collect(inputs, "claim")

    if errors:
        return ReferenceClosure(None, tuple(sorted(errors)))
    return ReferenceClosure(
        ClaimReferences(
            fact_ids=sorted(found["fact"]),
            evidence_ids=sorted(found["evidence"]),
            quote_ids=sorted(found["quote"]),
            trace_ids=sorted(traces),
        ),
        (),
    )
