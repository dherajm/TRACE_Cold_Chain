"""`build_trace` and the value helpers (T-1, T-2, T-3, T-4b, REG-1, C-10; owner decisions 2026-10-31).

Generic pointers and IDs; Clock rule IDs are used only because they are registered.
"""

from typing import Any

import pytest

from app.dossier.canonical import canonical_json
from app.models.common import Basis, Source
from app.models.output_layout import baseline_impact
from app.models.provenance import InputRef, SupportingInput
from app.models.traces import TraceDraft, run_output_input, trace_id_for
from app.traces.builder import TraceBuildError, build_trace, echo_value, placeholder_value, traced_value
from app.traces.closure import resolve_reference_closure
from app.traces.registry import compose_rule_versions
from tests.unit.traces.test_registry import ALL_TABLES, versions

REGISTRY = compose_rule_versions(ALL_TABLES, versions=versions())
SOURCES = {("fact", "f-opening"): Source.USER_INPUT, ("fact", "f-demand"): Source.USER_INPUT,
           ("fact", "f-arrival"): Source.SIMULATED, ("profile_parameter", "P-1"): Source.SIMULATED}
PROJECTION, STOCKOUT, UNMET = baseline_impact("projection"), baseline_impact("stockout_day"), baseline_impact("total_unmet_demand")


def fact(fact_id: str, value: Any = 1, path: str | None = None, rule: str = "CLK-01") -> SupportingInput:
    return SupportingInput(ref=InputRef(kind="fact", id=fact_id, path=path), basis=Basis.USER_PROVIDED, value=value,
                           rule_ids=[rule])


def config(config_id: str) -> SupportingInput:
    return SupportingInput(ref=InputRef(kind="config", id=config_id, path=None), basis=Basis.ASSUMPTION, value=1,
                           rule_ids=["CLK-01"])


def draft(output_ref: str, inputs: list[SupportingInput], rule: str = "CLK-01", version: str = "clock-v1",
          **intermediate: Any) -> TraceDraft:
    return TraceDraft(output_ref=output_ref, rule_id=rule, rule_version=version, inputs=inputs,
                      intermediate_values=intermediate)


def chain() -> list[TraceDraft]:
    return [
        draft(PROJECTION, [fact("f-opening", 4200), fact("f-demand", 420)], end_of_day=[3780, 3360]),
        draft(STOCKOUT, [run_output_input(PROJECTION, basis=Basis.DERIVED, value=[], rule_ids=["CLK-04"])], rule="CLK-04"),
        draft(UNMET, [run_output_input(PROJECTION, basis=Basis.DERIVED, value=[], rule_ids=["CLK-06"]),
                      fact("f-arrival", 12, rule="CLK-06")], rule="CLK-06"),
    ]


def build(drafts: list[TraceDraft]) -> Any:
    return build_trace(drafts, rule_versions=REGISTRY, input_sources=SOURCES)


# --- Entries -------------------------------------------------------------------------------------


def test_entries_follow_draft_order_with_pointer_derived_ids() -> None:
    trace = build(chain())
    assert [e.output_ref for e in trace.entries] == [PROJECTION, STOCKOUT, UNMET]
    assert all(e.trace_id == trace_id_for(e.output_ref) for e in trace.entries)
    assert trace.entry(STOCKOUT).rule_version == "clock-v1"


def test_identical_drafts_build_identical_traces() -> None:
    first, second = build(chain()), build(chain())
    assert canonical_json([e.model_dump(mode="json") for e in first.entries]) == \
        canonical_json([e.model_dump(mode="json") for e in second.entries])


def test_inputs_are_sorted_by_kind_id_and_path() -> None:
    trace = build([draft(PROJECTION, [fact("f-opening"), config("c-1"), fact("f-demand", path="/0/day")])])
    assert [(i.ref.kind, i.ref.id) for i in trace.entry(PROJECTION).inputs] == [
        ("config", "c-1"), ("fact", "f-demand"), ("fact", "f-opening")]


def test_duplicate_input_is_rejected() -> None:
    with pytest.raises(TraceBuildError, match="more than once"):
        build([draft(PROJECTION, [fact("f-opening"), fact("f-opening")])])


# --- Sources (C-10; D-E2 stays fail-closed) ------------------------------------------------------


def test_source_propagates_through_run_outputs() -> None:
    trace = build(chain())
    assert trace.entry(PROJECTION).source == Source.USER_INPUT  # all user facts
    assert trace.entry(STOCKOUT).source == Source.USER_INPUT  # inherits the projection's source
    assert trace.entry(UNMET).source == Source.SIMULATED  # a simulated fact joins


def test_config_inputs_are_excluded_and_config_alone_fails_closed() -> None:
    assert build([draft(PROJECTION, [fact("f-opening"), config("c-1")])]).entry(PROJECTION).source == Source.USER_INPUT
    with pytest.raises(TraceBuildError, match="none is invented"):
        build([draft(PROJECTION, [config("c-1")])])
    with pytest.raises(TraceBuildError, match="none is invented"):
        build([draft(PROJECTION, [])])


def test_unknown_input_source_is_never_assumed() -> None:
    with pytest.raises(TraceBuildError, match="no source is known for fact 'f-other'"):
        build([draft(PROJECTION, [fact("f-other")])])


@pytest.mark.parametrize("source", [Source.SAP_HANA_CLOUD, Source.TRACE_WORKFLOW])
def test_undecided_or_workflow_sources_are_rejected(source: Source) -> None:
    with pytest.raises(TraceBuildError):
        build_trace([draft(PROJECTION, [fact("f-x")])], rule_versions=REGISTRY, input_sources={("fact", "f-x"): source})


# --- No cycles, no ambiguous producers (T-1, D-F) ----------------------------------------------------


def test_forward_reference_is_rejected() -> None:
    drafts = chain()
    with pytest.raises(TraceBuildError, match="not produced by an earlier draft"):
        build([drafts[1], drafts[0]])


def test_self_reference_is_rejected() -> None:
    own = draft(STOCKOUT, [run_output_input(STOCKOUT, basis=Basis.DERIVED, value=1, rule_ids=["CLK-04"])], rule="CLK-04")
    with pytest.raises(TraceBuildError, match="not produced by an earlier draft"):
        build([own])


def test_reference_whose_id_is_not_its_paths_trace_id_is_rejected() -> None:
    wrong = SupportingInput(ref=InputRef(kind="run_output", id=trace_id_for("/elsewhere"), path=PROJECTION),
                            basis=Basis.DERIVED, value=1, rule_ids=["CLK-04"])
    with pytest.raises(TraceBuildError, match="is not the trace ID of"):
        build([chain()[0], draft(STOCKOUT, [wrong], rule="CLK-04")])


def test_second_producer_of_an_output_is_rejected() -> None:
    with pytest.raises(TraceBuildError, match="already produced"):
        build([chain()[0], chain()[0]])


def test_trace_id_collision_is_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.models.traces as traces
    import app.traces.builder as builder

    for module in (builder, traces):  # a SHA-256 prefix collision cannot be produced for real
        monkeypatch.setattr(module, "trace_id_for", lambda output_ref: "rt-" + "0" * 32)
    with pytest.raises(TraceBuildError, match="collides"):
        build([draft(PROJECTION, [fact("f-opening")]), draft(STOCKOUT, [fact("f-demand")], rule="CLK-04")])


# --- Rule versions (REG-1) ------------------------------------------------------------------------


def test_unregistered_rule_is_rejected() -> None:
    with pytest.raises(TraceBuildError, match="'GDP-TEMP-01' is not registered"):
        build([draft(PROJECTION, [fact("f-opening")], rule="GDP-TEMP-01", version="v2")])


def test_draft_version_must_equal_the_registered_version() -> None:
    with pytest.raises(TraceBuildError, match="has version 'clock-v1', not 'clock-v2'"):
        build([draft(PROJECTION, [fact("f-opening")], version="clock-v2")])


# --- Closure round trip --------------------------------------------------------------------------------


def test_built_trace_resolves_a_complete_reference_closure() -> None:
    trace = build(chain())
    result = resolve_reference_closure(value_trace_id=trace.entry(UNMET).trace_id, inputs=[], entries=trace.entries)
    assert result.errors == ()
    assert result.references is not None
    assert result.references.trace_ids == sorted(trace_id_for(p) for p in (PROJECTION, UNMET))
    assert result.references.fact_ids == ["f-arrival", "f-demand", "f-opening"]


# --- Value helpers ----------------------------------------------------------------------------------


def test_traced_value_carries_its_entry() -> None:
    trace = build(chain())
    value = traced_value(trace, UNMET, 420, unit="inventory_units", basis=Basis.DERIVED)
    entry = trace.entry(UNMET)
    assert (value.trace_id, value.source, value.supporting_inputs) == (entry.trace_id, entry.source, list(entry.inputs))
    assert value.basis_summary == {Basis.DERIVED: 1, Basis.USER_PROVIDED: 1}
    unknown = traced_value(trace, UNMET, None, unit="inventory_units", basis=Basis.UNKNOWN, unknown_reason="arrival unknown")
    assert unknown.unknown_reason == "arrival unknown" and unknown.supporting_inputs == list(entry.inputs)
    with pytest.raises(TraceBuildError, match="no trace entry produces"):
        traced_value(trace, "/nowhere", 1, unit=None, basis=Basis.DERIVED)


def test_echo_keeps_its_input_reference_and_invents_no_trace() -> None:
    ref = InputRef(kind="fact", id="f-arrival", path=None)
    echo = echo_value(ref, value=12, unit="day", basis=Basis.SIMULATED, source=Source.SIMULATED)
    assert echo.trace_id is None and echo.value == 12 and echo.source == Source.SIMULATED
    assert [(i.ref, i.basis, i.value, i.rule_ids) for i in echo.supporting_inputs] == [(ref, Basis.SIMULATED, 12, [])]
    with pytest.raises(TraceBuildError, match="not a run_output"):
        echo_value(InputRef(kind="run_output", id=trace_id_for("/x"), path="/x"), value=1, unit=None,
                   basis=Basis.DERIVED, source=Source.SIMULATED)


def test_placeholder_references_its_cause() -> None:
    trace = build(chain())
    cause = [run_output_input(UNMET, basis=Basis.DERIVED, value=420, rule_ids=[])]
    unknown = placeholder_value(trace, unit="day", cause=cause, input_sources=SOURCES, unknown_reason="not evaluable")
    assert (unknown.basis, unknown.value, unknown.trace_id, unknown.source) == (Basis.UNKNOWN, None, None, Source.SIMULATED)
    not_applicable = placeholder_value(trace, unit="day", cause=[fact("f-demand")], input_sources=SOURCES)
    assert (not_applicable.null_meaning, not_applicable.source) == ("not_applicable", Source.USER_INPUT)


def test_placeholder_without_a_cause_fails_closed() -> None:
    with pytest.raises(TraceBuildError, match="none is invented"):
        placeholder_value(build(chain()), unit=None, cause=[], input_sources=SOURCES)
    with pytest.raises(TraceBuildError, match="not produced"):
        placeholder_value(build(chain()), unit=None, input_sources=SOURCES,
                          cause=[run_output_input("/missing", basis=Basis.DERIVED, value=1, rule_ids=[])])
