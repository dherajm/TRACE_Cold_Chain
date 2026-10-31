"""Pointer-derived trace IDs (T-1, TID-1; owner decisions 2026-10-31) and trace drafts."""

import hashlib
import re

import pytest
from pydantic import ValidationError

from app.models.common import TRACE_ID_PATTERN, json_pointer
from app.models.traces import TraceDraft, TraceEntry, run_output_input, trace_id_for

ARRIVAL = "/analyzer_output/transport_estimates/alternatives/ALT-AIR/arrival_day"


def test_trace_id_is_rt_and_32_hex_digits_of_the_pointer_hash() -> None:
    expected = "rt-" + hashlib.sha256(ARRIVAL.encode("utf-8")).hexdigest()[:32]
    assert trace_id_for(ARRIVAL) == expected
    assert re.fullmatch(TRACE_ID_PATTERN, expected)


def test_trace_id_is_deterministic_and_distinct_per_pointer() -> None:
    assert trace_id_for(ARRIVAL) == trace_id_for(ARRIVAL)
    others = {trace_id_for(ARRIVAL.replace("ALT-AIR", name)) for name in ("ALT-SUEZ", "ALT-CAPE", "ALT-RAIL")}
    assert len(others) == 3 and trace_id_for(ARRIVAL) not in others


def test_escaped_ids_give_distinct_trace_ids() -> None:
    # An ID containing "/" or "~" is escaped (P-07), so it never collides with a nested path.
    escaped = json_pointer("alternatives", "EU/AS~1", "arrival_day")
    nested = json_pointer("alternatives", "EU", "AS~1", "arrival_day")
    assert escaped == "/alternatives/EU~1AS~01/arrival_day"
    assert trace_id_for(escaped) != trace_id_for(nested)


def entry(**overrides: object) -> dict[str, object]:
    return {"trace_id": trace_id_for(ARRIVAL), "source": "simulated", "output_ref": ARRIVAL, "rule_id": "TT-09",
            "rule_version": "ttce-time-v1", "inputs": [], "intermediate_values": {}, **overrides}


def test_trace_entry_id_must_be_derived_from_its_output_ref() -> None:
    assert TraceEntry.model_validate(entry()).trace_id == trace_id_for(ARRIVAL)
    with pytest.raises(ValidationError, match="trace_id_for"):
        TraceEntry.model_validate(entry(trace_id=trace_id_for("/other")))
    with pytest.raises(ValidationError):
        TraceEntry.model_validate(entry(trace_id="tr-1"))


def test_run_output_input_names_the_producer_by_pointer() -> None:
    item = run_output_input(ARRIVAL, basis="derived", value=5, rule_ids=["CLK-01"])
    assert (item.ref.kind, item.ref.id, item.ref.path) == ("run_output", trace_id_for(ARRIVAL), ARRIVAL)


def test_trace_draft_is_an_entry_without_id_and_source() -> None:
    draft = TraceDraft(output_ref=ARRIVAL, rule_id="TT-09", rule_version="ttce-time-v1", inputs=[],
                       intermediate_values={"t": [{"leg": 1, "end_hour": 90}]})
    assert set(TraceDraft.model_fields) == set(TraceEntry.model_fields) - {"trace_id", "source"}
    assert draft.intermediate_values == {"t": [{"leg": 1, "end_hour": 90}]}
    with pytest.raises(ValidationError):
        TraceDraft(output_ref=ARRIVAL, rule_id="TT-09", rule_version="ttce-time-v1", inputs=[],
                   intermediate_values={"t": [{"hours": 1.5}]})
    with pytest.raises(ValidationError):
        TraceDraft(output_ref="analyzer_output/x", rule_id="TT-09", rule_version="v", inputs=[], intermediate_values={})
