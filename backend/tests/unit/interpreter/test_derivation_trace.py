"""SEN-DER-01 derivation traces on real interpreter facts (FR-SEN-11, FR-TRC-01; owner decision 2026-10-31).

Each active derived fact gets one entry at `/derived_inputs/<name>`, reading its
parents with their bases and values; direct inputs get none. Missing parents,
cycles, and incomplete provenance are refused, never guessed.
"""

import pytest

from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.interpreter.boundary import to_fact
from app.interpreter.rules import INTERPRETER_DERIVATION_VERSION, SEN_DER_01
from app.interpreter.trace import DerivationTraceError, derivation_input_sources, derivation_trace_drafts, derived_inputs
from app.models.common import Basis, Source
from app.models.facts import Fact
from app.models.output_layout import DERIVED_INPUTS, derived_input
from app.models.scenario import _Scenario
from app.models.traces import trace_id_for
from app.traces.builder import TraceBuildError, build_trace
from app.traces.closure import resolve_reference_closure
from app.traces.registry import compose_rule_versions
from tests.unit.interpreter.builders import COMPLETE, adapter_fact, context, interpret, raw, scenario_of, without
from tests.unit.interpreter.derived_builders import chained, derivation_trace, derived_facts, named, replaced
from tests.unit.traces.test_registry import versions

ARRIVAL = derived_input("new_arrival_day")


def contract_facts(scenario: _Scenario) -> list[Fact]:
    by_id = {f.fact_id: f for f in scenario.facts}
    return [to_fact(f, by_id) for f in scenario.active_facts()]


def test_one_derived_fact_from_two_user_inputs() -> None:
    facts = derived_facts(9, 6)
    arrival, original, delay = (named(facts, n) for n in ("new_arrival_day", "original_arrival_day", "delay_days"))
    (entry,) = derivation_trace(facts).entries
    assert (entry.output_ref, entry.trace_id, entry.rule_id, entry.rule_version, entry.source) == (
        ARRIVAL, trace_id_for(ARRIVAL), SEN_DER_01, INTERPRETER_DERIVATION_VERSION, Source.USER_INPUT)
    assert [(i.ref.kind, i.ref.id, i.basis, i.value, i.rule_ids) for i in entry.inputs] == sorted([
        ("fact", original.fact_id, Basis.USER_PROVIDED, 9, [SEN_DER_01]),
        ("fact", delay.fact_id, Basis.USER_PROVIDED, 6, [SEN_DER_01])])
    assert entry.intermediate_values == {"fact_id": arrival.fact_id, "operands": ["original_arrival_day", "delay_days"],
                                         "derivation": "original_arrival_day + delay_days"}
    # The parents and their bases stay on the fact itself.
    assert arrival.derived_from == [original.fact_id, delay.fact_id] and arrival.basis == Basis.DERIVED
    assert [(i.ref.id, i.basis, i.rule_ids) for i in arrival.supporting_inputs] == [
        (original.fact_id, Basis.USER_PROVIDED, [SEN_DER_01]), (delay.fact_id, Basis.USER_PROVIDED, [SEN_DER_01])]


def test_the_traced_value_is_the_fact_with_its_entry() -> None:
    facts = derived_facts(9, 6)
    trace = derivation_trace(facts)
    value = derived_inputs(facts, trace.by_output_ref, prefix=DERIVED_INPUTS)["new_arrival_day"]
    assert (value.value, value.unit, value.basis, value.source, value.trace_id) == (
        15, "day", Basis.DERIVED, Source.USER_INPUT, trace_id_for(ARRIVAL))
    assert value.supporting_inputs == trace.entries[0].inputs and value.basis_summary == {Basis.USER_PROVIDED: 2}


def test_simulated_and_user_parents_give_a_simulated_derivation() -> None:
    ctx = context(adapter_facts=(adapter_fact("original_arrival_day", 9, "day"),))
    facts = contract_facts(scenario_of(interpret(raw(structured_facts=without(
        "new_arrival_day", delay_days={"value": 6, "unit": "day"})), ctx)))
    arrival = named(facts, "new_arrival_day")
    (entry,) = derivation_trace(facts).entries
    assert arrival.source == entry.source == Source.SIMULATED  # any simulated input makes it simulated (C-10)
    assert sorted(i.basis for i in entry.inputs) == sorted([Basis.SIMULATED, Basis.USER_PROVIDED])
    assert "ad-1" in arrival.derived_from


def test_direct_inputs_get_no_trace_entry() -> None:
    facts = contract_facts(scenario_of(interpret(raw(structured_facts=dict(COMPLETE)))))  # a direct arrival day
    assert derivation_trace_drafts(facts, prefix=DERIVED_INPUTS) == []
    assert derived_inputs(facts, {}, prefix=DERIVED_INPUTS) == {}
    assert len(derivation_trace(derived_facts(9, 6)).entries) == 1  # only the derived fact, not its eight siblings


def test_recursive_derivations_are_traced_parents_first_and_closed_transitively() -> None:
    facts = chained(derived_facts(9, 6))
    trace = derivation_trace(facts)
    assert [e.output_ref for e in trace.entries] == [ARRIVAL, derived_input("latest_arrival_day")]
    later = trace.entries[1]
    assert [(i.ref.kind, i.ref.path) for i in later.inputs] == [("fact", None), ("run_output", ARRIVAL)]
    value = derived_inputs(facts, trace.by_output_ref, prefix=DERIVED_INPUTS)["latest_arrival_day"]
    closure = resolve_reference_closure(value_trace_id=value.trace_id, inputs=value.supporting_inputs,
                                        entries=trace.entries)
    assert closure.errors == () and closure.references is not None
    direct = sorted([named(facts, "original_arrival_day").fact_id, named(facts, "delay_days").fact_id, "f-buffer"])
    assert closure.references.fact_ids == direct  # the derived fact is reached through its entry, not its ID
    assert closure.references.trace_ids == sorted([trace_id_for(ARRIVAL), later.trace_id])


def test_a_missing_parent_is_refused() -> None:
    facts = derived_facts(9, 6)
    delay = named(facts, "delay_days")
    with pytest.raises(DerivationTraceError, match="missing fact"):
        derivation_trace_drafts([f for f in facts if f is not delay], prefix=DERIVED_INPUTS)


def test_a_superseded_parent_is_refused() -> None:
    facts = derived_facts(9, 6)
    stale = replaced(facts, named(facts, "delay_days").fact_id, superseded_by="id-99")
    with pytest.raises(DerivationTraceError, match="superseded fact"):
        derivation_trace_drafts(stale, prefix=DERIVED_INPUTS)


def test_a_cycle_is_refused() -> None:
    facts = chained(derived_facts(9, 6))
    arrival = named(facts, "new_arrival_day")
    looped = replaced(facts, arrival.fact_id, derived_from=["f-latest", named(facts, "delay_days").fact_id])
    with pytest.raises(DerivationTraceError, match="cycle"):
        derivation_trace_drafts(looped, prefix=DERIVED_INPUTS)


@pytest.mark.parametrize(("changes", "message"), [
    ({"value": 16}, "not the sum"),
    ({"supporting_inputs": []}, "supporting_inputs"),
    ({"basis": "user_provided", "supporting_inputs": []}, "or neither"),
])
def test_incomplete_or_inconsistent_derivations_are_refused(changes: dict[str, object], message: str) -> None:
    facts = derived_facts(9, 6)
    arrival = named(facts, "new_arrival_day")
    if message == "supporting_inputs":  # the Fact contract itself requires supporting inputs for basis derived
        with pytest.raises(ValueError, match=message):
            replaced(facts, arrival.fact_id, **changes)
        return
    with pytest.raises(DerivationTraceError, match=message):
        derivation_trace_drafts(replaced(facts, arrival.fact_id, **changes), prefix=DERIVED_INPUTS)


def test_supporting_inputs_must_list_exactly_the_parents_under_sen_der_01() -> None:
    facts = derived_facts(9, 6)
    arrival = named(facts, "new_arrival_day")
    wrong = [{**i.model_dump(mode="json"), "rule_ids": ["original_arrival_day + delay_days"]} for i in arrival.supporting_inputs]
    with pytest.raises(DerivationTraceError, match="exactly its parents"):
        derivation_trace_drafts(replaced(facts, arrival.fact_id, supporting_inputs=wrong), prefix=DERIVED_INPUTS)
    with pytest.raises(DerivationTraceError, match="exactly its parents"):
        derivation_trace_drafts(replaced(facts, arrival.fact_id, supporting_inputs=[
            {**arrival.supporting_inputs[0].model_dump(mode="json"), "basis": "simulated"},
            arrival.supporting_inputs[1].model_dump(mode="json")]), prefix=DERIVED_INPUTS)


def test_two_active_derived_facts_with_one_name_are_refused() -> None:
    facts = derived_facts(9, 6)
    twin = named(facts, "new_arrival_day").model_dump(mode="json") | {"fact_id": "f-twin"}
    with pytest.raises(DerivationTraceError, match="two active derived facts"):
        derivation_trace_drafts([*facts, Fact.model_validate(twin)], prefix=DERIVED_INPUTS)


def test_a_derived_value_needs_its_own_entry_and_source() -> None:
    facts = derived_facts(9, 6)
    with pytest.raises(DerivationTraceError, match="no SEN-DER-01 trace entry"):
        derived_inputs(facts, {}, prefix=DERIVED_INPUTS)
    entries = derivation_trace(facts).by_output_ref
    arrival = named(facts, "new_arrival_day")
    with pytest.raises(DerivationTraceError, match="no SEN-DER-01 trace entry"):  # same name, another fact
        derived_inputs(replaced(facts, arrival.fact_id, fact_id="f-other"), entries, prefix=DERIVED_INPUTS)
    with pytest.raises(DerivationTraceError, match="has source"):
        derived_inputs(replaced(facts, arrival.fact_id, source="simulated"), entries, prefix=DERIVED_INPUTS)


def test_the_rule_must_be_registered_at_its_version() -> None:
    facts = derived_facts(9, 6)
    drafts = derivation_trace_drafts(facts, prefix=DERIVED_INPUTS)
    unregistered = compose_rule_versions([CLOCK_RULE_TABLE], versions=versions())
    with pytest.raises(TraceBuildError, match="not registered"):
        build_trace(drafts, rule_versions=unregistered, input_sources=derivation_input_sources(facts))
    assert {d.rule_version for d in drafts} == {"sen-derivation-v1"}


def test_trace_ids_and_entries_are_deterministic() -> None:
    first, again = derivation_trace(derived_facts(9, 6)), derivation_trace(derived_facts(9, 6))
    assert first.entries == again.entries and first.entries[0].trace_id == trace_id_for("/derived_inputs/new_arrival_day")
    changed = derivation_trace(derived_facts(9, 7)).entries[0]
    assert changed.trace_id == first.entries[0].trace_id and changed.inputs != first.entries[0].inputs
