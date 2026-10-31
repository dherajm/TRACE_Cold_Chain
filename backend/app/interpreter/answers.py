"""Clarification answers, fact confirmations, and type confirmation (FR-SEN-10, FR-RTE-02; contracts §2.4, §2.5).

- A value becomes a `user_provided` fact (method `clarification_answer`).
- "unknown" leaves the input missing (`answered_unknown`); nothing is defaulted.
  For an input whose schema accepts "unknown" (D3), the answer is a fact with
  value "unknown" instead, so a result can cite it.
- An assumption needs a value and a rationale; its fact has basis `assumption`.
- Answering a conflict question resolves it: from then on only the user's
  answer is used for that input.
- A new user answer supersedes earlier user-entered facts for the same input;
  adapter and derived facts are never superseded by it.
- An unknown question or fact ID is `UNKNOWN_REFERENCE` (P-15, owner-approved).

Any error rejects the whole request and leaves the scenario unchanged.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from app.interpreter.intake import (
    ASSUMPTION_RATIONALE_REQUIRED,
    UNKNOWN_REFERENCE,
    _check_fact_value,
    _error,
    _IntakeContext,
    _InterpretResult,
    _is_json,
    _recompute,
)
from app.interpreter.missing import _usable
from app.interpreter.questions import NONE_OF_THESE, _group_options
from app.models.common import (
    AssumptionKind,
    Basis,
    Confirmation,
    ExtractionMethod,
    ScenarioSubtype,
    ScenarioType,
    TypeStatus,
)
from app.models.errors import ContractError
from app.models.scenario import AnswerForm, _Fact, _Scenario

USER_METHODS = (ExtractionMethod.STRUCTURED_INPUT, ExtractionMethod.CLARIFICATION_ANSWER, ExtractionMethod.WORKSPACE_EDIT)


@dataclass(frozen=True)
class _Answer:
    question_id: str
    form: AnswerForm
    value: Any = None  # for a required group: {input: {"value": …, "unit": …}} for one option
    unit: str | None = None
    rationale: str | None = None
    evidence_ids: Sequence[str] = ()


@dataclass(frozen=True)
class _TypeConfirmation:
    scenario_type: str  # a ScenarioType value, or "none_of_these"
    subtype: str | None = None


def _accepts_unknown(ctx: _IntakeContext, target: str, kind: str) -> bool:
    fields = [f for schema in ctx.schemas for f in schema.input_schema if f.name == target]
    return kind != "required_group" and bool(fields) and all(f.allows_unknown for f in fields)


def _unit_of(ctx: _IntakeContext, target: str) -> Any:
    return next(f.unit for schema in ctx.schemas for f in schema.input_schema if f.name == target)


def _entries(
    answer: _Answer, target: str, kind: str, ctx: _IntakeContext, scenario: _Scenario, where: str
) -> list[tuple[str, Any, Any]] | ContractError:
    """The (input, value, unit) triples a value or assumption answer provides.

    A required-group answer gives the inputs of one option that are still
    missing; inputs the scenario already has may be left out.
    """
    if kind != "required_group":
        return [(target, answer.value, answer.unit)]
    options = _group_options(ctx.schemas, target)
    value = answer.value
    present = {
        name for names in options.values() for name in names
        if _usable(scenario.facts, name, scenario.answered_unknown, scenario.resolved_inputs)
    }
    if not isinstance(value, Mapping) or not value or not any(
        set(value) <= set(names) and set(names) <= set(value) | present for names in options.values()
    ):
        choices = " or ".join(str(list(names)) for names in options.values())
        return _error(where, f"answer {target} with the missing inputs of one option: {choices}")
    entries = []
    for name, entry in value.items():
        if not isinstance(entry, Mapping) or "value" not in entry or not set(entry) <= {"value", "unit"}:
            return _error(f"{where}.{name}", "each input is {value, unit}")
        entries.append((name, entry["value"], entry.get("unit")))
    return entries


def _apply_answers(
    scenario: _Scenario,
    answers: Sequence[_Answer],
    confirmations: Sequence[tuple[str, bool]],
    type_confirmation: _TypeConfirmation | None,
    ctx: _IntakeContext,
) -> _InterpretResult:
    errors: list[ContractError] = []
    questions = {q.question_id: q for q in scenario.clarification_questions}
    conflicts = {str(c.conflict_id): c for c in scenario.conflicts}
    facts = list(scenario.facts)
    answered_unknown = list(scenario.answered_unknown)
    resolved = list(scenario.resolved_inputs)
    scenario_type, subtype, type_status = scenario.scenario_type, scenario.scenario_subtype, scenario.type_status

    if type_confirmation is not None:
        chosen, chosen_subtype = type_confirmation.scenario_type, type_confirmation.subtype
        valid_type = chosen == NONE_OF_THESE or (chosen in ScenarioType.__members__.values() and chosen != ScenarioType.OTHER)
        valid_subtype = chosen_subtype is None or (chosen != NONE_OF_THESE and chosen_subtype in ScenarioSubtype.__members__.values())
        if not (valid_type and valid_subtype):
            errors.append(_error("type_confirmation", "choose a listed scenario type (and a valid subtype), or none_of_these"))
        else:
            # "None of these" sets the type to other (EC-RTE-02).
            scenario_type = ScenarioType.OTHER if chosen == NONE_OF_THESE else ScenarioType(chosen)
            subtype = ScenarioSubtype(chosen_subtype) if chosen_subtype else None
            type_status = TypeStatus.CONFIRMED

    seen: set[str] = set()
    for index, answer in enumerate(answers):
        where = f"answers.{index}"
        question = questions.get(answer.question_id)
        if answer.question_id in seen:
            errors.append(_error(where, f"question {answer.question_id} is answered more than once"))
            continue
        seen.add(answer.question_id)
        if question is None:
            errors.append(_error(where, f"unknown question {answer.question_id}", UNKNOWN_REFERENCE))
            continue
        if question.target in ("type_confirmation", "analyzer_choice"):
            errors.append(_error(where, "answer this question through type_confirmation or the analyzer choice"))
            continue
        if answer.form not in question.accepted_answer_forms:
            errors.append(_error(where, f"this question accepts {list(question.accepted_answer_forms)}"))
            continue
        kind, target = question.target, question.target_ref or ""
        if kind == "conflict":
            conflict = conflicts.get(target)
            if conflict is None:
                errors.append(_error(where, f"unknown conflict {target}", UNKNOWN_REFERENCE))
                continue
            target, kind = conflict.input_name, "conflict"
            resolved.append(target)
        if answer.form == "unknown" and not _accepts_unknown(ctx, target, kind):
            answered_unknown.append(target)  # stays missing; never defaulted (EC-SEN-08)
            continue
        if answer.form == "unknown":
            answer = replace(answer, value="unknown", unit=_unit_of(ctx, target))
        if answer.form == "assumption" and not (isinstance(answer.rationale, str) and answer.rationale.strip()):
            errors.append(_error(where, "an assumption needs a rationale", ASSUMPTION_RATIONALE_REQUIRED))  # EC-SEN-10
            continue
        if not isinstance(answer.evidence_ids, (list, tuple)) or not all(isinstance(i, str) for i in answer.evidence_ids):
            errors.append(_error(f"{where}.evidence_ids", "evidence_ids must be a list of evidence IDs"))
            continue
        entries = _entries(answer, target, kind, ctx, scenario, where)
        if isinstance(entries, ContractError):
            errors.append(entries)
            continue
        answered_unknown = [name for name in answered_unknown if name != target]
        for name, value, unit in entries:
            if value is None or not _is_json(value):
                errors.append(_error(where, f"{name} needs a value without floating-point numbers"))
                continue
            problems = _check_fact_value(ctx.schemas, name, value, unit, where)
            if problems:
                errors += problems
                continue
            fact = _Fact(
                fact_id=ctx.ids(), name=name, value=value, unit=unit,
                basis=Basis.ASSUMPTION if answer.form == "assumption" else Basis.USER_PROVIDED,
                evidence_ids=tuple(answer.evidence_ids), extraction_method=ExtractionMethod.CLARIFICATION_ANSWER,
                confirmation=Confirmation.CONFIRMED, entered_by=ctx.actor_id, entered_at=ctx.now, mapping_status="mapped",
                assumption_kind=AssumptionKind.USER if answer.form == "assumption" else None,
                rationale=answer.rationale if answer.form == "assumption" else None,
            )
            facts = [
                replace(f, superseded_by=fact.fact_id)
                if f.name == name and f.superseded_by is None and f.extraction_method in USER_METHODS else f
                for f in facts
            ]
            facts.append(fact)
            answered_unknown = [n for n in answered_unknown if n != name]

    for fact_id, confirm in confirmations:
        matches = [i for i, f in enumerate(facts) if f.fact_id == fact_id and f.superseded_by is None
                   and f.confirmation == Confirmation.PROPOSED]
        if not matches:
            errors.append(_error("confirmations", f"no proposed fact {fact_id}", UNKNOWN_REFERENCE))
        elif confirm:
            # Confirmed by an authenticated user, so user_provided (spec §7.1).
            facts[matches[0]] = replace(facts[matches[0]], confirmation=Confirmation.CONFIRMED, basis=Basis.USER_PROVIDED)

    if errors:
        return _InterpretResult(scenario, (), scenario.clarification_questions, tuple(errors))
    updated = _recompute(
        replace(
            scenario, scenario_type=scenario_type, scenario_subtype=subtype, type_status=type_status, facts=tuple(facts),
            answered_unknown=tuple(dict.fromkeys(answered_unknown)), resolved_inputs=tuple(dict.fromkeys(resolved)),
        ),
        ctx,
    )
    before = {f.fact_id for f in scenario.facts} | {f.fact_id for f in ctx.adapter_facts}
    new_facts = tuple(f for f in updated.facts if f.fact_id not in before)
    return _InterpretResult(updated, new_facts, updated.clarification_questions, ())
