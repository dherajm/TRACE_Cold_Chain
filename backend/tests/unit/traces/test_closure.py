"""Transitive reference closure (D-F; AGENT_CONTRACTS.md §10.4 rules 4-5)."""

from typing import Any

from app.models.provenance import SupportingInput
from app.models.traces import TraceEntry
from app.traces.closure import resolve_reference_closure


def si(kind: str, ref_id: str, path: str | None = None) -> SupportingInput:
    basis = "derived" if kind == "run_output" else "user_provided"
    return SupportingInput.model_validate({"ref": {"kind": kind, "id": ref_id, "path": path}, "basis": basis, "value": 1, "rule_ids": ["R"]})


def out(trace_id: str, output_ref: str) -> SupportingInput:
    return si("run_output", trace_id, output_ref)


def entry(trace_id: str, output_ref: str, inputs: list[SupportingInput]) -> TraceEntry:
    return TraceEntry.model_validate({"trace_id": trace_id, "source": "user_input", "output_ref": output_ref, "rule_id": "R-1",
                                      "rule_version": "v1", "inputs": [i.model_dump(mode="json") for i in inputs],
                                      "intermediate_values": {}})


# arrival (tr-a) <- clock day (tr-c) <- claim value (tr-v); evidence and quote enter upstream.
CHAIN = [
    entry("tr-a", "alt.arrival_day", [si("fact", "f-ready"), si("quote", "q-1"), si("profile_parameter", "leg-1")]),
    entry("tr-c", "alt.stockout_day", [out("tr-a", "alt.arrival_day"), si("fact", "f-demand"), si("evidence", "ev-9")]),
    entry("tr-v", "alt.unmet", [out("tr-c", "alt.stockout_day"), si("fact", "f-opening")]),
    entry("tr-x", "other.output", [si("fact", "f-unrelated")]),
]


def as_dict(closure: Any) -> dict[str, list[str]]:
    assert closure.errors == (), closure.errors
    return closure.references.model_dump(mode="json")


def test_closure_follows_run_outputs_transitively_and_collects_upstream_ids() -> None:
    result = resolve_reference_closure(value_trace_id="tr-v", inputs=CHAIN[2].inputs, entries=CHAIN)
    assert as_dict(result) == {
        "fact_ids": ["f-demand", "f-opening", "f-ready"],
        "evidence_ids": ["ev-9"],
        "quote_ids": ["q-1"],
        "trace_ids": ["tr-a", "tr-c", "tr-v"],
    }


def test_unrelated_entries_are_not_included() -> None:
    result = resolve_reference_closure(value_trace_id="tr-v", inputs=CHAIN[2].inputs, entries=CHAIN)
    assert "tr-x" not in as_dict(result)["trace_ids"]


def test_claim_without_value_uses_its_own_inputs() -> None:
    result = resolve_reference_closure(value_trace_id=None, inputs=[out("tr-c", "alt.stockout_day"), si("fact", "f-z")], entries=CHAIN)
    assert as_dict(result)["trace_ids"] == ["tr-a", "tr-c"]
    assert as_dict(result)["fact_ids"] == ["f-demand", "f-ready", "f-z"]


def test_lists_are_code_point_sorted_regardless_of_input_order() -> None:
    entries = [entry("é", "o.1", []), entry("B", "o.2", []), entry("a", "o.3", [])]
    inputs = [out("é", "o.1"), out("a", "o.3"), out("B", "o.2")]
    first = resolve_reference_closure(value_trace_id=None, inputs=inputs, entries=entries)
    second = resolve_reference_closure(value_trace_id=None, inputs=list(reversed(inputs)), entries=list(reversed(entries)))
    assert as_dict(first)["trace_ids"] == ["B", "a", "é"] == as_dict(second)["trace_ids"]


def test_shared_upstream_entry_is_visited_once() -> None:
    entries = [entry("tr-base", "base", [si("fact", "f-1")]), entry("tr-l", "l", [out("tr-base", "base")]),
               entry("tr-r", "r", [out("tr-base", "base")])]
    result = resolve_reference_closure(value_trace_id=None, inputs=[out("tr-l", "l"), out("tr-r", "r")], entries=entries)
    assert as_dict(result)["trace_ids"] == ["tr-base", "tr-l", "tr-r"]


def test_unresolved_trace_is_rejected() -> None:
    result = resolve_reference_closure(value_trace_id="tr-missing", inputs=[], entries=CHAIN)
    assert result.references is None
    assert result.errors == ("claim value: trace entry 'tr-missing' does not exist",)


def test_unresolved_upstream_run_output_is_rejected() -> None:
    entries = [entry("tr-v", "v", [out("tr-gone", "g")])]
    result = resolve_reference_closure(value_trace_id="tr-v", inputs=[], entries=entries)
    assert result.errors == ("trace entry 'tr-v': trace entry 'tr-gone' does not exist",)


def test_path_must_match_the_producing_output_ref() -> None:
    result = resolve_reference_closure(value_trace_id=None, inputs=[out("tr-a", "alt.cost")], entries=CHAIN)
    assert result.references is None
    assert "does not match trace entry 'tr-a' output_ref 'alt.arrival_day'" in result.errors[0]


def test_cycle_is_rejected() -> None:
    entries = [entry("tr-1", "o1", [out("tr-2", "o2")]), entry("tr-2", "o2", [out("tr-1", "o1")])]
    result = resolve_reference_closure(value_trace_id="tr-1", inputs=[], entries=entries)
    assert result.references is None
    assert result.errors == ("cycle through trace entry 'tr-1'",)


def test_self_reference_is_a_cycle() -> None:
    result = resolve_reference_closure(value_trace_id="tr-s", inputs=[], entries=[entry("tr-s", "s", [out("tr-s", "s")])])
    assert result.errors == ("cycle through trace entry 'tr-s'",)


def test_duplicate_trace_ids_are_rejected() -> None:
    result = resolve_reference_closure(value_trace_id=None, inputs=[], entries=[entry("tr-d", "a", []), entry("tr-d", "b", [])])
    assert result.errors == ("duplicate trace entry 'tr-d'",)


def test_errors_are_sorted_and_deterministic() -> None:
    inputs = [out("tr-z", "z"), out("tr-y", "y")]
    first = resolve_reference_closure(value_trace_id=None, inputs=inputs, entries=[])
    second = resolve_reference_closure(value_trace_id=None, inputs=list(reversed(inputs)), entries=[])
    assert first.errors == second.errors == tuple(sorted(first.errors))
