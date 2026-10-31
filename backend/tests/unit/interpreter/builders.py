"""Intake contexts and inputs for interpreter and router tests.

The production `transport_disruption` schema is used, with generic values.
"""

import itertools
import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.analyzers.base import _schema_ref
from app.analyzers.transport_disruption.analyzer import TransportDisruptionAnalyzer
from app.interpreter.answers import _Answer, _apply_answers, _TypeConfirmation
from app.interpreter.intake import _IntakeContext, _interpret, _InterpretResult
from app.interpreter.keywords import _KeywordTable, _parse_keyword_table
from app.models.common import Basis, Confirmation, ExtractionMethod, ScenarioType
from app.models.scenario import _Fact, _Question, _Scenario

KEYWORD_TABLE_FILE = Path(__file__).resolve().parents[3] / "app" / "interpreter" / "config" / "keyword_table_v1.json"
NOW = "2026-10-31T09:00:00+00:00"
RECOGNIZED = tuple(t for t in ScenarioType if t != ScenarioType.OTHER)


def keyword_table() -> _KeywordTable:
    return _parse_keyword_table(json.loads(KEYWORD_TABLE_FILE.read_text()))


def id_generator(prefix: str = "id") -> Callable[[], str]:
    counter: Iterator[int] = itertools.count(1)
    return lambda: f"{prefix}-{next(counter)}"


def context(**changes: Any) -> _IntakeContext:
    values: dict[str, Any] = {
        "schemas": (_schema_ref(TransportDisruptionAnalyzer()),),
        "recognized_types": RECOGNIZED,
        "keyword_table": keyword_table(),
        "adapter_facts": (),
        "coverage_findings": (),
        "actor_id": "user-1",
        "now": NOW,
        "ids": id_generator(),
        "data_origin": "user",
    }
    return _IntakeContext(**{**values, **changes})


def fact(name: str, value: Any, unit: str | None = None, **extra: Any) -> dict[str, Any]:
    return {name: {"value": value, "unit": unit, **extra}}


# Every required transport_disruption input, with a direct arrival day.
COMPLETE = {
    **fact("product_id", "P-1"),
    **fact("regulatory_profile", "gdp_cold_chain"),
    **fact("affected_shipment_id", "S-1"),
    **fact("new_arrival_day", 15, "day"),
    **fact("opening_inventory", 3000, "inventory_units"),
    **fact("daily_demand", 250, "inventory_units_per_day"),
    **fact("safety_stock", 500, "inventory_units"),
    **fact("scheduled_receipts", [], "inventory_units"),
}


def raw(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {"scenario_id": "scn-1", "declared_type": "transport_disruption", "structured_facts": dict(COMPLETE)}
    for key, value in changes.items():
        if value is ...:
            values.pop(key, None)
        else:
            values[key] = value
    return values


def without(*names: str, **extra: Any) -> dict[str, Any]:
    facts = {k: v for k, v in COMPLETE.items() if k not in names}
    return {**facts, **extra}


def interpret(data: Any = None, ctx: _IntakeContext | None = None) -> _InterpretResult:
    return _interpret(raw() if data is None else data, ctx or context())


def scenario_of(result: _InterpretResult) -> _Scenario:
    assert not result.errors and result.scenario is not None, result.errors
    return result.scenario


def answer(
    scenario: _Scenario,
    answers: tuple[_Answer, ...] = (),
    type_confirmation: _TypeConfirmation | None = None,
    confirmations: tuple[tuple[str, bool], ...] = (),
    ctx: _IntakeContext | None = None,
) -> _InterpretResult:
    return _apply_answers(scenario, answers, confirmations, type_confirmation, ctx or context(ids=id_generator("a")))


def question(scenario: _Scenario, target_ref: str | None = None, target: str | None = None) -> _Question:
    found = [q for q in scenario.clarification_questions
             if (target_ref is None or q.target_ref == target_ref) and (target is None or q.target == target)]
    assert len(found) == 1, scenario.clarification_questions
    return found[0]


def conflict_question(scenario: _Scenario, input_name: str) -> _Question:
    (conflict,) = [c for c in scenario.conflicts if c.input_name == input_name]
    return question(scenario, str(conflict.conflict_id))


def usable(scenario: _Scenario, name: str) -> list[_Fact]:
    return [f for f in scenario.active_facts() if f.name == name and f.confirmation == Confirmation.CONFIRMED]


def adapter_fact(name: str, value: Any, unit: str | None = None, fact_id: str = "ad-1") -> _Fact:
    return _Fact(fact_id, name, value, unit, Basis.SIMULATED, (), ExtractionMethod.ADAPTER, Confirmation.CONFIRMED,
                 "simulated_adapter", NOW, "mapped")


def proposed(scenario: _Scenario, name: str, value: Any, unit: str | None = None) -> _Scenario:
    """Add an LLM-style proposed fact (the optional path; never created offline)."""
    extra = _Fact("p-1", name, value, unit, Basis.USER_PROVIDED, (), ExtractionMethod.LLM_PROPOSED, Confirmation.PROPOSED,
                  "user-1", NOW, "mapped")
    return replace(scenario, facts=scenario.facts + (extra,))
