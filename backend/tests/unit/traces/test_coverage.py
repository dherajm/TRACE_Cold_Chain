"""Trace coverage (FR-TRC-04; spec EC-TRC-01)."""

from app.traces.builder import _CoverageGap, validate_trace_coverage


def test_complete_traces_have_no_gaps() -> None:
    outputs = {"/alternatives/ALT-AIR/arrival_day": "tr-1", "/baseline_impact/stockout_day": "tr-2"}
    assert validate_trace_coverage(outputs, ["tr-1", "tr-2", "tr-3"]) == []


def test_ec_trc_01_output_without_a_trace_entry_fails() -> None:
    outputs = {"/alternatives/ALT-AIR/arrival_day": "tr-1", "/alternatives/ALT-AIR/cost/total": None}
    assert validate_trace_coverage(outputs, ["tr-1"]) == [
        _CoverageGap("/alternatives/ALT-AIR/cost/total", None, "output has no trace entry"),
    ]


def test_unresolved_trace_reference_fails() -> None:
    gaps = validate_trace_coverage({"a": "tr-9"}, ["tr-1"])
    assert [(g.output_ref, g.trace_id) for g in gaps] == [("a", "tr-9")]


def test_gaps_are_in_output_order_regardless_of_input_order() -> None:
    first = validate_trace_coverage({"b": None, "a": "x"}, [])
    second = validate_trace_coverage({"a": "x", "b": None}, [])
    assert first == second
    assert [g.output_ref for g in first] == ["a", "b"]


def test_no_outputs_means_no_gaps() -> None:
    assert validate_trace_coverage({}, []) == []
