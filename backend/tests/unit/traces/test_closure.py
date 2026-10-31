"""Transitive reference closure (D-F; AGENT_CONTRACTS.md §10.4 rules 4-5).

Trace IDs are derived from output pointers (T-1), so entries and references are
built from pointers; `tid(p)` is the trace ID of the entry producing `p`.
"""

from typing import Any

from app.models.provenance import SupportingInput
from app.models.traces import TraceEntry, trace_id_for as tid
from app.traces.closure import resolve_reference_closure


def si(kind: str, ref_id: str, path: str | None = None) -> SupportingInput:
    basis = "derived" if kind == "run_output" else "user_provided"
    return SupportingInput.model_validate({"ref": {"kind": kind, "id": ref_id, "path": path}, "basis": basis, "value": 1, "rule_ids": ["R"]})


def out(output_ref: str, path: str | None = None) -> SupportingInput:
    """A reference to the entry producing `output_ref`; `path` differs only to test a mismatch."""
    return si("run_output", tid(output_ref), path or output_ref)


def entry(output_ref: str, inputs: list[SupportingInput]) -> TraceEntry:
    return TraceEntry.model_validate({"trace_id": tid(output_ref), "source": "user_input", "output_ref": output_ref,
                                      "rule_id": "R-1", "rule_version": "v1",
                                      "inputs": [i.model_dump(mode="json") for i in inputs], "intermediate_values": {}})


# arrival <- clock day <- claim value; evidence and quote enter upstream.
CHAIN = [
    entry("/alt/arrival_day", [si("fact", "f-ready"), si("quote", "q-1"), si("profile_parameter", "leg-1")]),
    entry("/alt/stockout_day", [out("/alt/arrival_day"), si("fact", "f-demand"), si("evidence", "ev-9")]),
    entry("/alt/unmet", [out("/alt/stockout_day"), si("fact", "f-opening")]),
    entry("/other/output", [si("fact", "f-unrelated")]),
]


def as_dict(closure: Any) -> dict[str, list[str]]:
    assert closure.errors == (), closure.errors
    return closure.references.model_dump(mode="json")


def test_closure_follows_run_outputs_transitively_and_collects_upstream_ids() -> None:
    result = resolve_reference_closure(value_trace_id=tid("/alt/unmet"), inputs=CHAIN[2].inputs, entries=CHAIN)
    assert as_dict(result) == {
        "fact_ids": ["f-demand", "f-opening", "f-ready"],
        "evidence_ids": ["ev-9"],
        "quote_ids": ["q-1"],
        "trace_ids": sorted([tid("/alt/arrival_day"), tid("/alt/stockout_day"), tid("/alt/unmet")]),
    }


def test_unrelated_entries_are_not_included() -> None:
    result = resolve_reference_closure(value_trace_id=tid("/alt/unmet"), inputs=CHAIN[2].inputs, entries=CHAIN)
    assert tid("/other/output") not in as_dict(result)["trace_ids"]


def test_claim_without_value_uses_its_own_inputs() -> None:
    result = resolve_reference_closure(value_trace_id=None, inputs=[out("/alt/stockout_day"), si("fact", "f-z")], entries=CHAIN)
    assert as_dict(result)["trace_ids"] == sorted([tid("/alt/arrival_day"), tid("/alt/stockout_day")])
    assert as_dict(result)["fact_ids"] == ["f-demand", "f-ready", "f-z"]


def test_lists_are_code_point_sorted_regardless_of_input_order() -> None:
    entries = [entry("/o/é", []), entry("/o/B", []), entry("/o/a", [])]
    inputs = [out("/o/é"), out("/o/a"), out("/o/B")]
    first = resolve_reference_closure(value_trace_id=None, inputs=inputs, entries=entries)
    second = resolve_reference_closure(value_trace_id=None, inputs=list(reversed(inputs)), entries=list(reversed(entries)))
    assert as_dict(first)["trace_ids"] == sorted(tid(p) for p in ("/o/é", "/o/B", "/o/a")) == as_dict(second)["trace_ids"]


def test_shared_upstream_entry_is_visited_once() -> None:
    entries = [entry("/base", [si("fact", "f-1")]), entry("/l", [out("/base")]), entry("/r", [out("/base")])]
    result = resolve_reference_closure(value_trace_id=None, inputs=[out("/l"), out("/r")], entries=entries)
    assert as_dict(result)["trace_ids"] == sorted([tid("/base"), tid("/l"), tid("/r")])


def test_unresolved_trace_is_rejected() -> None:
    result = resolve_reference_closure(value_trace_id=tid("/missing"), inputs=[], entries=CHAIN)
    assert result.references is None
    assert result.errors == (f"claim value: trace entry {tid('/missing')!r} does not exist",)


def test_unresolved_upstream_run_output_is_rejected() -> None:
    entries = [entry("/v", [out("/gone")])]
    result = resolve_reference_closure(value_trace_id=tid("/v"), inputs=[], entries=entries)
    assert result.errors == (f"trace entry {tid('/v')!r}: trace entry {tid('/gone')!r} does not exist",)


def test_path_must_match_the_producing_output_ref() -> None:
    result = resolve_reference_closure(value_trace_id=None, inputs=[out("/alt/arrival_day", "/alt/cost")], entries=CHAIN)
    assert result.references is None
    assert f"does not match trace entry {tid('/alt/arrival_day')!r} output_ref '/alt/arrival_day'" in result.errors[0]


def test_cycle_is_rejected() -> None:
    entries = [entry("/o1", [out("/o2")]), entry("/o2", [out("/o1")])]
    result = resolve_reference_closure(value_trace_id=tid("/o1"), inputs=[], entries=entries)
    assert result.references is None
    assert result.errors == (f"cycle through trace entry {tid('/o1')!r}",)


def test_self_reference_is_a_cycle() -> None:
    result = resolve_reference_closure(value_trace_id=tid("/s"), inputs=[], entries=[entry("/s", [out("/s")])])
    assert result.errors == (f"cycle through trace entry {tid('/s')!r}",)


def test_duplicate_trace_ids_are_rejected() -> None:
    # A trace ID is derived from its output_ref (T-1), so a duplicate ID is also a duplicate producer.
    result = resolve_reference_closure(value_trace_id=None, inputs=[], entries=[entry("/a", []), entry("/a", [])])
    assert result.errors == tuple(sorted([
        f"duplicate trace entry {tid('/a')!r}",
        f"output_ref '/a' is produced by more than one trace entry: {[tid('/a'), tid('/a')]}",
    ]))


def test_errors_are_sorted_and_deterministic() -> None:
    inputs = [out("/z"), out("/y")]
    first = resolve_reference_closure(value_trace_id=None, inputs=inputs, entries=[])
    second = resolve_reference_closure(value_trace_id=None, inputs=list(reversed(inputs)), entries=[])
    assert first.errors == second.errors == tuple(sorted(first.errors))
