"""Contract facts from real interpreter runs, with `new_arrival_day` derived (FR-SEN-11), and their SEN-DER-01 trace."""

from typing import Any

from app.interpreter.boundary import to_fact
from app.interpreter.intake import _IntakeContext
from app.interpreter.rules import DERIVATION_RULE_TABLE
from app.interpreter.trace import derivation_input_sources, derivation_trace_drafts
from app.models.facts import Fact
from app.models.output_layout import DERIVED_INPUTS
from app.traces.builder import Trace, build_trace
from app.traces.registry import compose_rule_versions
from tests.unit.interpreter.builders import fact, interpret, raw, scenario_of, without
from tests.unit.traces.test_registry import versions


def derived_facts(original: int | None, delay: int, ctx: _IntakeContext | None = None, **values: Any) -> list[Fact]:
    """The active facts of a scenario whose arrival is derived from `original + delay` (one interpreter run).

    `original = None` leaves the original arrival day to the context's adapter facts.
    """
    structured = without("new_arrival_day", **fact("delay_days", delay, "day"))
    if original is not None:
        structured.update(fact("original_arrival_day", original, "day"))
    for name, value in values.items():
        structured[name] = {**structured[name], "value": value}
    scenario = scenario_of(interpret(raw(structured_facts=structured), ctx))
    by_id = {f.fact_id: f for f in scenario.facts}
    return [to_fact(f, by_id) for f in scenario.active_facts()]


def named(facts: list[Fact], name: str) -> Fact:
    (found,) = [f for f in facts if f.name == name]
    return found


def derivation_trace(facts: list[Fact]) -> Trace:
    registry = compose_rule_versions([DERIVATION_RULE_TABLE], versions=versions())
    return build_trace(derivation_trace_drafts(facts, prefix=DERIVED_INPUTS), rule_versions=registry,
                       input_sources=derivation_input_sources(facts))


def chained(facts: list[Fact], *, buffer: int = 2) -> list[Fact]:
    """A second derived fact on top of the first (constructed: the interpreter never derives from a derived fact)."""
    arrival = named(facts, "new_arrival_day")
    base = arrival.model_dump(mode="json")
    extra = Fact.model_validate({
        **base, "fact_id": "f-buffer", "name": "buffer_days", "value": buffer, "unit": "day", "basis": "user_provided",
        "source": "user_input", "extraction_method": "structured_input", "derived_from": [], "supporting_inputs": [],
        "entered_by": "user-1"})
    later = Fact.model_validate({
        **base, "fact_id": "f-latest", "name": "latest_arrival_day", "value": arrival.value + buffer,
        "derived_from": [arrival.fact_id, "f-buffer"],
        "supporting_inputs": [
            {"ref": {"kind": "fact", "id": arrival.fact_id, "path": None}, "basis": "derived", "value": arrival.value,
             "rule_ids": ["SEN-DER-01"]},
            {"ref": {"kind": "fact", "id": "f-buffer", "path": None}, "basis": "user_provided", "value": buffer,
             "rule_ids": ["SEN-DER-01"]}]})
    return [*facts, extra, later]


def replaced(facts: list[Fact], target: str, **changes: Any) -> list[Fact]:
    """`facts` with the fact whose ID is `target` changed (validated again)."""
    return [Fact.model_validate({**f.model_dump(mode="json"), **changes}) if f.fact_id == target else f for f in facts]
