"""Server-set intake data origin (I-1, owner decision 2026-10-31; spec §7.1, §11; contracts §1.6 item 5).

A simulated fixture loaded through the normal intake path stays simulated; the
client can never set or override the origin; answers and confirmations stay the user's.
"""

from typing import Any

import pytest

from app.interpreter.answers import _Answer
from app.interpreter.boundary import to_fact
from app.interpreter.intake import FIELD_INVALID
from app.models.common import Basis, Confirmation, ExtractionMethod, Source
from app.models.scenario import _Fact, _Scenario
from tests.unit.interpreter.builders import (
    answer,
    context,
    fact,
    id_generator,
    interpret,
    proposed,
    question,
    raw,
    scenario_of,
    usable,
    without,
)

def fixture() -> Any:
    return context(data_origin="simulated_fixture")


def by_id(scenario: _Scenario) -> dict[str, _Fact]:
    return {f.fact_id: f for f in scenario.facts}


def sources(scenario: _Scenario) -> dict[str, Source]:
    return {f.name: to_fact(f, by_id(scenario)).source for f in scenario.active_facts()}


def errors_of(data: Any) -> dict[str | None, str]:
    result = interpret(data, fixture())
    assert result.scenario is None
    return {e.field: e.code for e in result.errors}


def test_fixture_facts_are_simulated() -> None:
    s = scenario_of(interpret(raw(), fixture()))
    assert {f.basis for f in s.facts} == {Basis.SIMULATED}
    assert {f.extraction_method for f in s.facts} == {ExtractionMethod.STRUCTURED_INPUT}  # still the normal intake path
    assert set(sources(s).values()) == {Source.SIMULATED}


def test_user_facts_stay_user_provided() -> None:
    s = scenario_of(interpret(raw()))
    assert {f.basis for f in s.facts} == {Basis.USER_PROVIDED}
    assert set(sources(s).values()) == {Source.USER_INPUT}


def test_values_and_everything_else_are_unchanged_by_the_origin() -> None:
    user, simulated = scenario_of(interpret(raw())), scenario_of(interpret(raw(), fixture()))
    assert [(f.fact_id, f.name, f.value, f.unit) for f in user.facts] == [
        (f.fact_id, f.name, f.value, f.unit) for f in simulated.facts]
    assert (user.missing_inputs, user.conflicts, user.type_status) == (
        simulated.missing_inputs, simulated.conflicts, simulated.type_status)


def test_fact_derived_from_fixture_facts_is_simulated() -> None:
    data = raw(structured_facts=without("new_arrival_day", **fact("original_arrival_day", 9, "day"), **fact("delay_days", 6, "day")))
    s = scenario_of(interpret(data, fixture()))
    (arrival,) = usable(s, "new_arrival_day")
    converted = to_fact(arrival, by_id(s))
    assert (converted.value, converted.basis, converted.source) == (15, Basis.DERIVED, Source.SIMULATED)
    assert {item.basis for item in converted.supporting_inputs} == {Basis.SIMULATED}


def test_answers_in_a_fixture_scenario_stay_the_users() -> None:
    s = scenario_of(interpret(raw(structured_facts=without("safety_stock")), fixture()))
    qid = question(s, "safety_stock").question_id
    updated = scenario_of(answer(s, (_Answer(qid, "value", 500, "inventory_units"),),
                                 ctx=context(ids=id_generator("a"), data_origin="simulated_fixture")))
    (stock,) = usable(updated, "safety_stock")
    assert (stock.basis, to_fact(stock, by_id(updated)).source) == (Basis.USER_PROVIDED, Source.USER_INPUT)
    assert sources(updated)["opening_inventory"] == Source.SIMULATED


def test_fixture_and_user_operands_derive_a_simulated_value() -> None:
    # The fixture supplies original_arrival_day; the user answers the arrival group with delay_days.
    data = raw(structured_facts=without("new_arrival_day", **fact("original_arrival_day", 9, "day")))
    s = scenario_of(interpret(data, fixture()))
    qid = question(s, "current_plan_arrival").question_id
    updated = scenario_of(answer(s, (_Answer(qid, "value", {"delay_days": {"value": 6, "unit": "day"}}),)))
    (arrival,) = usable(updated, "new_arrival_day")
    converted = to_fact(arrival, by_id(updated))
    assert (converted.value, converted.source) == (15, Source.SIMULATED)  # simulated and user parents
    assert {item.basis for item in converted.supporting_inputs} == {Basis.SIMULATED, Basis.USER_PROVIDED}


def test_confirming_a_proposed_fact_is_the_users() -> None:
    s = proposed(scenario_of(interpret(raw(structured_facts=without("safety_stock")), fixture())), "safety_stock", 500,
                 "inventory_units")
    updated = scenario_of(answer(s, confirmations=(("p-1", True),),
                                 ctx=context(ids=id_generator("a"), data_origin="simulated_fixture")))
    (stock,) = [f for f in updated.facts if f.fact_id == "p-1"]
    assert (stock.basis, stock.confirmation) == (Basis.USER_PROVIDED, Confirmation.CONFIRMED)


# --- The client cannot set or override the origin -------------------------------------------------------


def test_client_origin_field_is_rejected() -> None:
    assert errors_of({**raw(), "data_origin": "simulated_fixture"}) == {"data_origin": FIELD_INVALID}


@pytest.mark.parametrize("extra", [{"basis": "simulated"}, {"data_origin": "user"}, {"source": "simulated"}])
def test_client_cannot_label_a_fact(extra: dict[str, str]) -> None:
    data = raw(structured_facts={**without("safety_stock"), **fact("safety_stock", 500, "inventory_units", **extra)})
    assert errors_of(data) == {"structured_facts.safety_stock": FIELD_INVALID}


def test_unknown_origin_is_a_contract_violation() -> None:
    with pytest.raises(ValueError, match="unknown data_origin"):
        interpret(raw(), context(data_origin="adapter"))
