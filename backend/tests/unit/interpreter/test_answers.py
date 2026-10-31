"""Clarification answers and confirmations (FR-SEN-09, FR-SEN-10, FR-RTE-02; contracts §2.4; EC-SEN-07 to EC-SEN-10, EC-RTE-02)."""

from typing import Any

import pytest

from app.interpreter.answers import _Answer, _TypeConfirmation
from app.interpreter.intake import ASSUMPTION_RATIONALE_REQUIRED, FIELD_INVALID, UNKNOWN_REFERENCE
from app.models.common import AssumptionKind, Basis, Confirmation, ExtractionMethod, ScenarioSubtype, ScenarioType, TypeStatus
from app.models.scenario import _Scenario
from tests.unit.interpreter.builders import (
    COMPLETE,
    adapter_fact,
    answer,
    conflict_question,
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

RED_SEA = {"scenario_id": "scn-1", "description": "Red Sea disruption is forcing reroutes."}


def missing_one(name: str) -> _Scenario:
    return scenario_of(interpret(raw(structured_facts=without(name))))


def errors_of(result: Any) -> dict[str | None, str]:
    assert result.errors
    return {e.field: e.code for e in result.errors}


# --- Value, unknown, assumption (FR-SEN-10) -----------------------------------------------------------------


def test_value_answer_becomes_a_user_provided_fact() -> None:
    s = missing_one("safety_stock")
    result = answer(s, (_Answer(question(s, "safety_stock").question_id, "value", 500, "inventory_units"),))
    updated = scenario_of(result)
    (stock,) = usable(updated, "safety_stock")
    assert (stock.value, stock.basis, stock.extraction_method, stock.entered_by) == (500, Basis.USER_PROVIDED, ExtractionMethod.CLARIFICATION_ANSWER, "user-1")
    assert updated.missing_inputs == () and updated.clarification_questions == ()
    assert [f.name for f in result.new_facts] == ["safety_stock"]


def test_value_answer_is_type_and_unit_checked() -> None:
    s = missing_one("safety_stock")
    qid = question(s, "safety_stock").question_id
    assert errors_of(answer(s, (_Answer(qid, "value", -5, "inventory_units"),))) == {"answers.0": FIELD_INVALID}
    assert errors_of(answer(s, (_Answer(qid, "value", 500, "kg"),))) == {"answers.0": FIELD_INVALID}
    assert errors_of(answer(s, (_Answer(qid, "value", None),))) == {"answers.0": FIELD_INVALID}


def test_ec_sen_08_unknown_answer_leaves_the_input_missing() -> None:
    s = missing_one("safety_stock")
    updated = scenario_of(answer(s, (_Answer(question(s, "safety_stock").question_id, "unknown"),)))
    assert [(m.input_name, m.reason) for m in updated.missing_inputs] == [("safety_stock", "answered_unknown")]
    assert usable(updated, "safety_stock") == []  # never defaulted
    assert question(updated, "safety_stock").target == "input"  # still asked


def test_a_later_value_replaces_an_unknown_answer() -> None:
    s = missing_one("safety_stock")
    s = scenario_of(answer(s, (_Answer(question(s, "safety_stock").question_id, "unknown"),)))
    s = scenario_of(answer(s, (_Answer(question(s, "safety_stock").question_id, "value", 500, "inventory_units"),)))
    assert s.missing_inputs == () and s.answered_unknown == ()


def test_ec_sen_09_assumption_for_delay_days_gives_a_derived_arrival() -> None:
    s = scenario_of(interpret(raw(structured_facts=without("new_arrival_day", **fact("original_arrival_day", 9, "day")))))
    q = question(s, "current_plan_arrival")
    assert "new_arrival_day or original_arrival_day + delay_days or current_node" in q.prompt
    updated = scenario_of(answer(s, (_Answer(q.question_id, "assumption", {"delay_days": {"value": 6, "unit": "day"}},
                                             rationale="carrier estimate"),)))
    (delay,) = usable(updated, "delay_days")
    assert (delay.value, delay.basis, delay.assumption_kind, delay.rationale) == (6, Basis.ASSUMPTION, AssumptionKind.USER, "carrier estimate")
    (arrival,) = usable(updated, "new_arrival_day")
    assert (arrival.value, arrival.basis, arrival.extraction_method) == (15, Basis.DERIVED, ExtractionMethod.DERIVED)
    assert updated.missing_inputs == () and updated.conflicts == ()


def test_derived_arrival_is_withdrawn_when_an_operand_is_answered_unknown() -> None:
    s = scenario_of(interpret(raw(structured_facts=without("new_arrival_day", **fact("original_arrival_day", 9, "day")))))
    q = question(s, "current_plan_arrival")
    s = scenario_of(answer(s, (_Answer(q.question_id, "value", {"delay_days": {"value": 6, "unit": "day"}}),)))
    assert [f.value for f in usable(s, "new_arrival_day")] == [15]
    adapter_ctx = context(adapter_facts=(adapter_fact("delay_days", 2, "day"),), ids=id_generator("d"))
    conflicted = scenario_of(answer(s, ctx=adapter_ctx))
    assert usable(conflicted, "new_arrival_day") == []  # operands in conflict: no derived value
    assert [c.input_name for c in conflicted.conflicts] == ["delay_days"]
    assert any(f.name == "new_arrival_day" and f.superseded_by == "withdrawn" for f in conflicted.facts)


def test_ec_sen_10_assumption_without_rationale_is_refused() -> None:
    s = missing_one("safety_stock")
    qid = question(s, "safety_stock").question_id
    for rationale in (None, "   "):
        result = answer(s, (_Answer(qid, "assumption", 500, "inventory_units", rationale=rationale),))
        assert errors_of(result) == {"answers.0": ASSUMPTION_RATIONALE_REQUIRED}
        assert result.scenario == s  # unchanged


# --- Required groups -------------------------------------------------------------------------------------


def test_group_answer_with_one_complete_option() -> None:
    s = missing_one("new_arrival_day")
    qid = question(s, "current_plan_arrival").question_id
    route_plan = {"current_node": {"value": "N-1"}, "destination_node": {"value": "N-2"},
                  "ready_day": {"value": 1, "unit": "day"}, "current_route_profile_id": {"value": "R-1"},
                  "shipment_quantity": {"value": "unknown", "unit": "inventory_units"},  # D3: unknown is an answer
                  "packaging_profile": {"value": "unknown"}, "temperature_excursions": {"value": []}}
    updated = scenario_of(answer(s, (_Answer(qid, "value", route_plan),)))
    assert updated.missing_inputs == ()
    assert [f.value for f in usable(updated, "shipment_quantity")] == ["unknown"]  # a fact the cost can cite
    assert sorted(f.name for f in usable(updated, "ready_day") + usable(updated, "current_node")) == ["current_node", "ready_day"]
    direct = scenario_of(answer(s, (_Answer(qid, "value", {"new_arrival_day": {"value": 20, "unit": "day"}}),)))
    assert [f.value for f in usable(direct, "new_arrival_day")] == [20]


@pytest.mark.parametrize("value", [{"current_node": {"value": "N-1"}}, {"new_arrival_day": 20}, 20, {},
                                   {"new_arrival_day": {"value": 20, "unit": "day"}, "current_node": {"value": "N"}},
                                   {"delay_days": {"value": 6, "unit": "day"}}])  # original_arrival_day is not present
def test_group_answer_must_be_exactly_one_option(value: Any) -> None:
    s = missing_one("new_arrival_day")
    assert errors_of(answer(s, (_Answer(question(s, "current_plan_arrival").question_id, "value", value),)))


# --- Conflicts (FR-SEN-11, FR-SEN-13, EC-SEN-07, EC-SEN-13) ------------------------------------------------------


def ec_sen_07() -> _Scenario:
    return scenario_of(interpret(raw(structured_facts={**COMPLETE, **fact("new_arrival_day", 12, "day"),
                                                        **fact("original_arrival_day", 8, "day"), **fact("delay_days", 5, "day")})))


def test_answering_a_conflict_resolves_it_and_the_answer_wins() -> None:
    s = ec_sen_07()
    updated = scenario_of(answer(s, (_Answer(conflict_question(s, "new_arrival_day").question_id, "value", 13, "day"),)))
    assert updated.conflicts == () and updated.missing_inputs == ()
    (arrival,) = usable(updated, "new_arrival_day")
    assert (arrival.value, arrival.extraction_method) == (13, ExtractionMethod.CLARIFICATION_ANSWER)
    assert updated.resolved_inputs == ("new_arrival_day",)
    superseded = [f for f in updated.facts if f.name == "new_arrival_day" and f.superseded_by is not None]
    assert {f.value for f in superseded} >= {12}  # the earlier user value is superseded, not deleted


def test_unknown_answer_to_a_conflict_leaves_the_input_missing() -> None:
    s = ec_sen_07()
    updated = scenario_of(answer(s, (_Answer(conflict_question(s, "new_arrival_day").question_id, "unknown"),)))
    assert updated.conflicts == ()
    assert [(m.input_name, m.reason) for m in updated.missing_inputs] == [("current_plan_arrival", "missing")]


def test_ec_sen_13_resolving_an_adapter_conflict() -> None:
    ctx = context(adapter_facts=(adapter_fact("regulatory_profile", "none_declared"),))
    s = scenario_of(interpret(raw(), ctx))
    q = conflict_question(s, "regulatory_profile")
    updated = scenario_of(answer(s, (_Answer(q.question_id, "value", "gdp_cold_chain"),),
                                 ctx=context(adapter_facts=ctx.adapter_facts, ids=id_generator("c"))))
    assert updated.conflicts == ()
    assert [f.value for f in usable(updated, "regulatory_profile") if f.extraction_method == ExtractionMethod.CLARIFICATION_ANSWER] == ["gdp_cold_chain"]
    assert any(f.fact_id == "ad-1" and f.superseded_by is None for f in updated.facts)  # adapter data is never superseded by a user


# --- Type confirmation (FR-RTE-02, EC-RTE-02) ----------------------------------------------------------------


def test_type_confirmation_lists_missing_inputs() -> None:
    s = scenario_of(interpret(RED_SEA))
    updated = scenario_of(answer(s, type_confirmation=_TypeConfirmation("transport_disruption", "route_disruption")))
    assert (updated.type_status, updated.scenario_type, updated.scenario_subtype) == (
        TypeStatus.CONFIRMED, ScenarioType.TRANSPORT_DISRUPTION, ScenarioSubtype.ROUTE_DISRUPTION,
    )
    assert {m.input_name for m in updated.missing_inputs} == {
        "product_id", "regulatory_profile", "affected_shipment_id", "opening_inventory", "daily_demand",
        "safety_stock", "scheduled_receipts", "current_plan_arrival",
    }
    assert len(updated.clarification_questions) == 8 and updated.facts == ()


def test_ec_rte_02_none_of_these_sets_type_other() -> None:
    s = scenario_of(interpret(RED_SEA))
    updated = scenario_of(answer(s, type_confirmation=_TypeConfirmation("none_of_these")))
    assert (updated.scenario_type, updated.scenario_subtype, updated.type_status) == (ScenarioType.OTHER, None, TypeStatus.CONFIRMED)
    assert updated.missing_inputs == () and updated.clarification_questions == ()


@pytest.mark.parametrize("confirmation", [_TypeConfirmation("other"), _TypeConfirmation("weather"),
                                          _TypeConfirmation("none_of_these", "route_disruption"),
                                          _TypeConfirmation("transport_disruption", "storm")])
def test_invalid_type_confirmation(confirmation: _TypeConfirmation) -> None:
    s = scenario_of(interpret(RED_SEA))
    assert errors_of(answer(s, type_confirmation=confirmation)) == {"type_confirmation": FIELD_INVALID}


def test_type_question_cannot_be_answered_as_an_input() -> None:
    s = scenario_of(interpret(RED_SEA))
    qid = question(s, target="type_confirmation").question_id
    assert errors_of(answer(s, (_Answer(qid, "value", "transport_disruption"),))) == {"answers.0": FIELD_INVALID}


# --- References and confirmations (P-15) -----------------------------------------------------------------------


def test_p15_unknown_question_id() -> None:
    s = missing_one("safety_stock")
    result = answer(s, (_Answer("no-such-question", "unknown"),))
    assert errors_of(result) == {"answers.0": UNKNOWN_REFERENCE} and result.scenario == s


def test_proposed_fact_is_unused_until_confirmed() -> None:
    s = proposed(missing_one("safety_stock"), "safety_stock", 500, "inventory_units")
    s = scenario_of(answer(s))  # recompute only
    assert [(m.input_name, m.reason) for m in s.missing_inputs] == [("safety_stock", "unconfirmed_proposal")]
    confirmed = scenario_of(answer(s, confirmations=(("p-1", True),)))
    (stock,) = usable(confirmed, "safety_stock")
    assert (stock.confirmation, stock.basis) == (Confirmation.CONFIRMED, Basis.USER_PROVIDED)
    assert confirmed.missing_inputs == ()
    rejected = scenario_of(answer(s, confirmations=(("p-1", False),)))
    assert rejected.missing_inputs == s.missing_inputs


def test_confirming_an_unknown_fact_is_refused() -> None:
    s = missing_one("safety_stock")
    assert errors_of(answer(s, confirmations=(("nope", True),))) == {"confirmations": UNKNOWN_REFERENCE}


def test_any_error_rejects_the_whole_request() -> None:
    s = missing_one("safety_stock")
    good = _Answer(question(s, "safety_stock").question_id, "value", 500, "inventory_units")
    result = answer(s, (good, _Answer("no-such-question", "unknown")))
    assert result.scenario == s and result.new_facts == ()


def test_adapter_facts_from_an_earlier_call_are_replaced_not_kept() -> None:
    s = scenario_of(interpret(raw(structured_facts=without("product_id")), context(adapter_facts=(adapter_fact("product_id", "P-1"),))))
    assert s.missing_inputs == ()
    updated = scenario_of(answer(s))  # the adapter no longer supplies product_id
    assert not any(f.extraction_method == ExtractionMethod.ADAPTER for f in updated.facts)
    assert [m.input_name for m in updated.missing_inputs] == ["product_id"]


def test_answer_may_link_evidence_given_as_a_json_list() -> None:
    s = missing_one("safety_stock")
    updated = scenario_of(answer(s, (_Answer(question(s, "safety_stock").question_id, "value", 500, "inventory_units",
                                             evidence_ids=["EV-1"]),)))
    assert usable(updated, "safety_stock")[0].evidence_ids == ("EV-1",)


def test_a_question_answered_twice_in_one_request_is_refused() -> None:
    s = missing_one("safety_stock")
    qid = question(s, "safety_stock").question_id
    result = answer(s, (_Answer(qid, "value", 500, "inventory_units"), _Answer(qid, "unknown")))
    assert errors_of(result) == {"answers.1": FIELD_INVALID} and result.scenario == s


def test_answer_form_must_be_accepted() -> None:
    s = scenario_of(interpret(RED_SEA))
    qid = question(s, target="type_confirmation").question_id
    assert errors_of(answer(s, (_Answer(qid, "unknown"),)))
