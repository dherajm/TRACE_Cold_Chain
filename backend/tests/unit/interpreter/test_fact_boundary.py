"""Scenario Interpreter contract boundary: `_Fact` -> `Fact` (AGENT_CONTRACTS.md §1.7; spec §7.1; C-10, P-51)."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.interpreter.boundary import FactNotRepresentable, to_fact
from app.interpreter.derivations import WITHDRAWN
from app.models.common import AssumptionKind, Basis, ExtractionMethod, Source
from app.models.facts import Fact
from app.models.provenance import InputRef, SupportingInput
from app.models.scenario import _Fact, _Scenario
from tests.unit.interpreter.builders import adapter_fact, context, fact, interpret, proposed, raw, scenario_of, usable, without


def by_id(scenario: _Scenario) -> dict[str, _Fact]:
    return {f.fact_id: f for f in scenario.facts}


def derived_scenario(*adapter: _Fact, **user_facts: dict[str, object]) -> _Scenario:
    facts = without("new_arrival_day", **{k: v for d in user_facts.values() for k, v in d.items()})
    return scenario_of(interpret(raw(structured_facts=facts), context(adapter_facts=adapter)))


def test_every_structured_fact_converts_as_user_input() -> None:
    s = scenario_of(interpret())
    facts = [to_fact(f, by_id(s)) for f in s.facts]
    assert facts and {f.source for f in facts} == {Source.USER_INPUT}
    for original, converted in zip(s.facts, facts, strict=True):
        assert (converted.fact_id, converted.name, converted.value, converted.unit, converted.basis) == (
            original.fact_id, original.name, original.value, original.unit, original.basis,
        )
        assert converted.supporting_inputs == [] and converted.derived_from == []


def test_adapter_fact_is_simulated() -> None:
    ad = adapter_fact("regulatory_profile", "gdp_cold_chain")
    converted = to_fact(ad, {ad.fact_id: ad})
    assert (converted.source, converted.basis, converted.extraction_method) == (Source.SIMULATED, Basis.SIMULATED, ExtractionMethod.ADAPTER)


def test_user_entered_value_with_simulated_basis_stays_simulated() -> None:
    (f, *_) = scenario_of(interpret()).facts
    sim = replace(f, basis=Basis.SIMULATED)
    assert to_fact(sim, {sim.fact_id: sim}).source == Source.SIMULATED


def test_derived_fact_lists_its_parents_with_the_derivation_rule() -> None:
    s = derived_scenario(user=fact("original_arrival_day", 9, "day") | fact("delay_days", 6, "day"))
    (arrival,) = usable(s, "new_arrival_day")
    converted = to_fact(arrival, by_id(s))
    parents = {p: by_id(s)[p] for p in arrival.derived_from}
    assert (converted.value, converted.basis, converted.source) == (15, Basis.DERIVED, Source.USER_INPUT)
    assert converted.derived_from == list(arrival.derived_from)
    assert converted.supporting_inputs == [
        SupportingInput(ref=InputRef(kind="fact", id=p.fact_id, path=None), basis=p.basis, value=p.value,
                        rule_ids=["SEN-DER-01"])
        for p in parents.values()
    ]


def test_derived_fact_with_mixed_parents_is_simulated() -> None:
    s = derived_scenario(adapter_fact("original_arrival_day", 9, "day"), user=fact("delay_days", 6, "day"))
    (arrival,) = usable(s, "new_arrival_day")
    converted = to_fact(arrival, by_id(s))
    assert {si.basis for si in converted.supporting_inputs} == {Basis.SIMULATED, Basis.USER_PROVIDED}
    assert (converted.value, converted.source) == (15, Source.SIMULATED)


def test_derived_fact_from_adapter_parents_only_is_simulated() -> None:
    s = derived_scenario(adapter_fact("original_arrival_day", 9, "day", fact_id="ad-1"),
                         adapter_fact("delay_days", 6, "day", fact_id="ad-2"))
    (arrival,) = usable(s, "new_arrival_day")
    assert to_fact(arrival, by_id(s)).source == Source.SIMULATED


def test_derived_source_recurses_through_derived_parents() -> None:
    s = derived_scenario(adapter_fact("original_arrival_day", 9, "day"), user=fact("delay_days", 6, "day"))
    (arrival,) = usable(s, "new_arrival_day")
    child = replace(arrival, fact_id="d-2", derived_from=(arrival.fact_id,), derivation="copy")
    facts = {**by_id(s), child.fact_id: child}
    assert to_fact(child, facts).source == Source.SIMULATED


# --- Refusals: nothing invented ----------------------------------------------------------------


def test_llm_proposed_fact_source_is_not_decided() -> None:
    s = proposed(scenario_of(interpret()), "delay_days", 6, "day")
    (p,) = [f for f in s.facts if f.extraction_method == ExtractionMethod.LLM_PROPOSED]
    with pytest.raises(FactNotRepresentable, match="not decided"):
        to_fact(p, by_id(s))


def test_withdrawn_fact_is_not_representable() -> None:
    s = derived_scenario(user=fact("original_arrival_day", 9, "day") | fact("delay_days", 6, "day"))
    (arrival,) = usable(s, "new_arrival_day")
    withdrawn = replace(arrival, superseded_by=WITHDRAWN)
    with pytest.raises(FactNotRepresentable, match="withdrawn"):
        to_fact(withdrawn, {**by_id(s), arrival.fact_id: withdrawn})


def test_superseded_fact_keeps_its_successor_id() -> None:
    (f, *_) = scenario_of(interpret()).facts
    old = replace(f, superseded_by="id-99")
    assert to_fact(old, {old.fact_id: old}).superseded_by == "id-99"


def test_derived_fact_without_a_rule_or_parent_is_refused() -> None:
    s = derived_scenario(user=fact("original_arrival_day", 9, "day") | fact("delay_days", 6, "day"))
    (arrival,) = usable(s, "new_arrival_day")
    with pytest.raises(FactNotRepresentable, match="no derivation rule"):
        to_fact(replace(arrival, derivation=None), by_id(s))
    orphan = replace(arrival, derived_from=("missing",))
    with pytest.raises(FactNotRepresentable, match="unknown facts"):
        to_fact(orphan, by_id(s))


def test_derivation_cycle_is_refused() -> None:
    s = derived_scenario(user=fact("original_arrival_day", 9, "day") | fact("delay_days", 6, "day"))
    (arrival,) = usable(s, "new_arrival_day")
    looped = replace(arrival, derived_from=(arrival.fact_id,))
    with pytest.raises(FactNotRepresentable, match="cycle"):
        to_fact(looped, {**by_id(s), arrival.fact_id: looped})


def test_derived_fact_with_no_parents_fails_closed() -> None:
    s = derived_scenario(user=fact("original_arrival_day", 9, "day") | fact("delay_days", 6, "day"))
    (arrival,) = usable(s, "new_arrival_day")
    with pytest.raises(ValueError, match="none is invented"):
        to_fact(replace(arrival, derived_from=()), by_id(s))


# --- The Fact model itself --------------------------------------------------------------------


def converted_fact() -> Fact:
    s = scenario_of(interpret())
    return to_fact(s.facts[0], by_id(s))


def test_fact_rejects_trace_workflow_and_inconsistent_derivation() -> None:
    base = converted_fact().model_dump()
    with pytest.raises(ValidationError, match="trace_workflow"):
        Fact.model_validate({**base, "source": "trace_workflow"})
    with pytest.raises(ValidationError):
        Fact.model_validate({**base, "extraction_method": "derived", "basis": "derived"})


def test_fact_assumption_rules() -> None:
    base = converted_fact().model_dump()
    with pytest.raises(ValidationError):
        Fact.model_validate({**base, "basis": "assumption"})
    with pytest.raises(ValidationError):
        Fact.model_validate({**base, "basis": "assumption", "assumption_kind": AssumptionKind.USER, "rationale": " "})
    ok = Fact.model_validate({**base, "basis": "assumption", "assumption_kind": AssumptionKind.USER, "rationale": "planner estimate"})
    assert ok.rationale == "planner estimate"


def test_fact_is_frozen_and_round_trips() -> None:
    f = converted_fact()
    assert Fact.model_validate_json(f.model_dump_json()) == f
    with pytest.raises(ValidationError):
        f.value = 1  # type: ignore[misc]
