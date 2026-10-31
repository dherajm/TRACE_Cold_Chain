"""Calculation traces (FR-TRC-01 to FR-TRC-04; AGENT_CONTRACTS.md §10.4; Technical Design §3.11).

Only the coverage check is implemented. `TraceBuilder` produces `TraceEntry`
records, whose required `source` for TRACE-computed entries waits on C-10;
Stock-out Clock entries also need rule IDs (C-08), and ranking and selection
rules have none defined yet. Output references are dot paths (P-07, Technical
Design default).
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass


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
