"""Scenario Interpreter: runtime intake (FR-SEN-01 to FR-SEN-13; contracts §2.3, §2.5).

Pure: no I/O, clock reads, randomness, or LLM. The orchestrator injects `now`,
the actor, an ID generator, the registered analyzers' schemas, the keyword
table, adapter facts, and analyzer coverage findings. Idempotency, the
duplicate-shipment check, and withdrawal need stored data and belong to the
orchestrator (FR-SEN-14 to FR-SEN-16, M9).

The description is stored verbatim and never parsed for instructions. Offline,
it yields no facts at all, only the keyword type suggestion (FR-SEN-02,
FR-SEN-05, FR-SEN-06). `name: value` parsing (FR-SEN-07) is Should and not built.

Owner-approved decisions applied:
- P-11: a structured fact may carry `evidence_ids`; assumptions come only from
  clarification answers. The orchestrator validates the links (FR-EVD-06).
- P-46: `scenario_id` is 1 to 64 characters from `A-Z a-z 0-9 . _ -`.
- I-1 (2026-10-31): `data_origin` is set by the server, never by the client. A
  simulated fixture loaded through this normal intake path keeps basis
  `simulated` (and so source `simulated`); every other structured fact is
  `user_provided`. Clarification answers and confirmations are always the user's.

Results are private structures until C-10 is decided (see app.models.scenario).
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Literal

from pydantic import TypeAdapter, ValidationError

from app.interpreter.derivations import _apply_derivations
from app.interpreter.keywords import _KeywordTable, _suggest_types
from app.interpreter.missing import _find_conflicts, _find_missing_inputs, _merge_findings
from app.interpreter.questions import _build_questions
from app.models.common import (
    Basis,
    Confirmation,
    ExtractionMethod,
    ModeClass,
    ScenarioSubtype,
    ScenarioType,
    TypeStatus,
)
from app.models.errors import ContractError
from app.models.provenance import IntegerJsonValue
from app.models.routing import AnalyzerSchemaRef, CoverageAssessment, InputSchemaField
from app.models.scenario import _Fact, _Question, _Scenario

SCENARIO_INPUT_EMPTY = "SCENARIO_INPUT_EMPTY"
FIELD_INVALID = "FIELD_INVALID"
UNKNOWN_REFERENCE = "UNKNOWN_REFERENCE"  # P-15
ASSUMPTION_RATIONALE_REQUIRED = "ASSUMPTION_RATIONALE_REQUIRED"

SCENARIO_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")  # P-46
INPUT_KEYS = frozenset({
    "scenario_id", "description", "structured_facts", "declared_type", "declared_subtype",
    "dataset_ref", "evidence", "candidate_options", "quotes",
})
DATASET_REF_KEYS = frozenset({"product_id", "current_node", "destination_node", "current_route_profile_id"})  # P-12
FACT_KEYS = frozenset({"value", "unit", "evidence_ids"})
_JSON = TypeAdapter(IntegerJsonValue)


@dataclass(frozen=True)
class _IntakeContext:
    schemas: tuple[AnalyzerSchemaRef, ...]
    recognized_types: tuple[ScenarioType, ...]
    keyword_table: _KeywordTable
    adapter_facts: tuple[_Fact, ...]  # basis simulated, method adapter
    coverage_findings: tuple[CoverageAssessment, ...]
    actor_id: str
    now: str
    ids: Callable[[], str]
    # I-1: who supplied the structured facts. Set only by the orchestrator (a fixture loader
    # passes "simulated_fixture"); no request field reaches it.
    data_origin: Literal["user", "simulated_fixture"]


@dataclass(frozen=True)
class _InterpretResult:
    scenario: _Scenario | None  # None when the input was rejected
    new_facts: tuple[_Fact, ...]  # for the orchestrator to persist and audit
    questions_raised: tuple[_Question, ...]
    errors: tuple[ContractError, ...]  # non-empty: rejected, nothing to persist but the audit


def _error(field: str | None, message: str, code: str = FIELD_INVALID) -> ContractError:
    return ContractError(code=code, field=field, message=message)


def _is_int(value: object, minimum: int | None = None) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and (minimum is None or value >= minimum)


def _is_json(value: object) -> bool:
    try:
        _JSON.validate_python(value)
    except ValidationError:
        return False
    return True


def _value_problem(field: InputSchemaField, value: object) -> str | None:
    """Type check against the schema (P-16 vocabulary); None when the value is valid."""
    if value == "unknown" and field.allows_unknown:
        return None  # an accepted answer, kept as a fact so a result can cite it (D3)
    kind = field.type
    if kind == "string":
        ok = isinstance(value, str) and bool(value.strip())
    elif kind == "day":
        ok = _is_int(value, 1)
    elif kind == "integer":
        ok = _is_int(value)
    elif kind == "inventory_units":
        ok = _is_int(value, 0)
    elif kind == "receipts":
        ok = isinstance(value, list) and all(
            isinstance(r, Mapping) and set(r) == {"day", "quantity"} and _is_int(r["day"], 1) and _is_int(r["quantity"], 0)
            for r in value
        )
    elif kind == "packaging_profile":
        keys = {"units_per_pallet", "gross_kg_per_pallet", "pallets_per_container"}
        ok = isinstance(value, Mapping) and set(value) == keys and all(_is_int(value[k], 1) for k in keys)
    elif kind == "mode_selection":
        ok = (isinstance(value, list) and bool(value) and len(set(map(str, value))) == len(value)
              and all(isinstance(v, str) and v in ModeClass.__members__.values() for v in value))
    elif kind == "currency":
        ok = isinstance(value, str) and re.fullmatch(r"[A-Z]{3}", value) is not None
    elif kind == "date":
        try:
            ok = isinstance(value, str) and date.fromisoformat(value).isoformat() == value
        except ValueError:
            ok = False
    elif kind == "json":
        ok = _is_json(value)
    else:
        raise ValueError(f"schema field {field.name} has unknown type {kind!r}")
    return None if ok else f"{field.name} must be {kind}"


def _schema_fields(schemas: Sequence[AnalyzerSchemaRef], name: str) -> list[InputSchemaField]:
    return [field for schema in schemas for field in schema.input_schema if field.name == name]


def _check_fact_value(schemas: Sequence[AnalyzerSchemaRef], name: str, value: object, unit: object, where: str) -> list[ContractError]:
    """FR-SEN-03: a type or unit error names the field. Every schema that defines the input must accept it."""
    errors = []
    for field in _schema_fields(schemas, name):
        if unit != field.unit:
            errors.append(_error(where, f"{name} takes unit {field.unit!r}, not {unit!r}"))
        elif (problem := _value_problem(field, value)) is not None:
            errors.append(_error(where, problem))
    return errors


def _known_type(scenario: _Scenario) -> bool:
    return scenario.type_status in (TypeStatus.DECLARED, TypeStatus.CONFIRMED) and scenario.scenario_type is not None


def _recompute(scenario: _Scenario, ctx: _IntakeContext) -> _Scenario:
    """Derivations, conflicts, missing inputs, and questions for the current facts (FR-SEN-08 to FR-SEN-13)."""
    # Adapter data is re-supplied by the orchestrator on every call; earlier adapter facts are replaced, never kept.
    facts = tuple(f for f in scenario.facts if f.extraction_method != ExtractionMethod.ADAPTER) + ctx.adapter_facts
    facts = _apply_derivations(facts, ctx.schemas, scenario.answered_unknown, scenario.resolved_inputs, now=ctx.now, ids=ctx.ids)
    conflicts = _find_conflicts(facts, scenario.answered_unknown, scenario.resolved_inputs, ctx.ids)
    missing = []
    if _known_type(scenario):
        relevant = [
            schema for schema in ctx.schemas
            if scenario.scenario_type in schema.scenario_types
            and (scenario.scenario_subtype is None or scenario.scenario_subtype in schema.subtypes)
        ]
        missing = _find_missing_inputs(relevant, facts, scenario.answered_unknown, scenario.resolved_inputs,
                                       {c.input_name for c in conflicts})
    missing, conflicts = _merge_findings(missing, conflicts, ctx.coverage_findings)
    questions = _build_questions(
        needs_type=scenario.type_status in (TypeStatus.SUGGESTED, TypeStatus.UNKNOWN),
        missing=missing, conflicts=conflicts, schemas=ctx.schemas, recognized_types=ctx.recognized_types, ids=ctx.ids,
    )
    return replace(scenario, facts=facts, missing_inputs=tuple(missing), conflicts=tuple(conflicts),
                   clarification_questions=questions)


def _validate_input(raw: Mapping[str, Any], schemas: Sequence[AnalyzerSchemaRef]) -> list[ContractError]:
    errors = [_error(key, "unknown scenario input field") for key in sorted(set(raw) - INPUT_KEYS)]
    if not isinstance(raw.get("scenario_id"), str) or not SCENARIO_ID.match(raw["scenario_id"]):
        errors.append(_error("scenario_id", "scenario_id must be 1 to 64 characters from A-Z a-z 0-9 . _ -"))
    description, facts = raw.get("description"), raw.get("structured_facts")
    if description is not None and not isinstance(description, str):
        errors.append(_error("description", "description must be text"))
    if facts is not None and not isinstance(facts, Mapping):
        errors.append(_error("structured_facts", "structured_facts must be an object of name → {value, unit}"))
    if not (isinstance(description, str) and description.strip()) and not (isinstance(facts, Mapping) and facts):
        errors.append(_error(None, "a description or structured facts are required", SCENARIO_INPUT_EMPTY))
    declared_type, declared_subtype = raw.get("declared_type"), raw.get("declared_subtype")
    if declared_type is not None and declared_type not in ScenarioType.__members__.values():
        errors.append(_error("declared_type", "unknown scenario type"))
    if declared_subtype is not None and declared_subtype not in ScenarioSubtype.__members__.values():
        errors.append(_error("declared_subtype", "unknown scenario subtype"))
    if declared_subtype is not None and declared_type is None:
        errors.append(_error("declared_subtype", "a subtype needs a declared type"))
    ref = raw.get("dataset_ref")
    if ref is not None and not (
        isinstance(ref, Mapping) and set(ref) <= DATASET_REF_KEYS and all(isinstance(v, str) and v.strip() for v in ref.values())
    ):
        errors.append(_error("dataset_ref", f"dataset_ref holds only text values for {sorted(DATASET_REF_KEYS)}"))
    for key in ("evidence", "candidate_options", "quotes"):
        if raw.get(key) is not None and not isinstance(raw[key], list):
            errors.append(_error(key, f"{key} must be a list"))
    if isinstance(facts, Mapping):
        for name, entry in facts.items():
            where = f"structured_facts.{name}"
            if not isinstance(entry, Mapping) or "value" not in entry or not set(entry) <= FACT_KEYS:
                errors.append(_error(where, "a structured fact is {value, unit, evidence_ids}; assumptions come only from clarification answers"))
                continue
            evidence_ids = entry.get("evidence_ids", [])
            if not isinstance(evidence_ids, list) or not all(isinstance(i, str) for i in evidence_ids):
                errors.append(_error(f"{where}.evidence_ids", "evidence_ids must be a list of evidence IDs"))
            if not _is_json(entry["value"]):
                errors.append(_error(where, "a value must be JSON without floating-point numbers"))
                continue
            errors += _check_fact_value(schemas, name, entry["value"], entry.get("unit"), where)
    return errors


def _interpret(raw: object, ctx: _IntakeContext) -> _InterpretResult:
    """Record a new scenario's facts, suggest its type, and list what is missing (contracts §2.3)."""
    if ctx.data_origin not in ("user", "simulated_fixture"):
        raise ValueError(f"unknown data_origin {ctx.data_origin!r}: the orchestrator sets it (I-1)")
    if not isinstance(raw, Mapping):
        return _InterpretResult(None, (), (), (_error(None, "the scenario input must be a JSON object"),))
    errors = _validate_input(raw, ctx.schemas)
    if errors:
        return _InterpretResult(None, (), (), tuple(errors))

    known_names = {field.name for schema in ctx.schemas for field in schema.input_schema}
    basis = Basis.SIMULATED if ctx.data_origin == "simulated_fixture" else Basis.USER_PROVIDED
    facts = tuple(
        _Fact(
            fact_id=ctx.ids(), name=name, value=entry["value"], unit=entry.get("unit"), basis=basis,
            evidence_ids=tuple(entry.get("evidence_ids", ())), extraction_method=ExtractionMethod.STRUCTURED_INPUT,
            confirmation=Confirmation.CONFIRMED, entered_by=ctx.actor_id, entered_at=ctx.now,
            mapping_status="mapped" if name in known_names else "unmapped",
        )
        for name, entry in (raw.get("structured_facts") or {}).items()
    )
    description = raw.get("description")
    if raw.get("declared_type") is not None:
        type_status, suggestions = TypeStatus.DECLARED, ()
        scenario_type = ScenarioType(raw["declared_type"])
        subtype = ScenarioSubtype(raw["declared_subtype"]) if raw.get("declared_subtype") else None
    else:
        suggestions = _suggest_types(description, ctx.keyword_table)
        type_status = TypeStatus.SUGGESTED if suggestions else TypeStatus.UNKNOWN
        single = len(suggestions) == 1
        scenario_type = suggestions[0].scenario_type if single else None
        subtype = suggestions[0].subtype if single else None

    scenario = _recompute(
        _Scenario(
            scenario_id=raw["scenario_id"], description=description, scenario_type=scenario_type,
            scenario_subtype=subtype, type_status=type_status, type_suggestions=suggestions, facts=facts,
            answered_unknown=(), resolved_inputs=(), missing_inputs=(), conflicts=(), clarification_questions=(),
            dataset_ref=dict(raw["dataset_ref"]) if raw.get("dataset_ref") else None,
        ),
        ctx,
    )
    adapter_ids = {fact.fact_id for fact in ctx.adapter_facts}
    new_facts = tuple(fact for fact in scenario.facts if fact.fact_id not in adapter_ids)
    return _InterpretResult(scenario, new_facts, scenario.clarification_questions, ())
