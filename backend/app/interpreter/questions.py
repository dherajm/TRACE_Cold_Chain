"""Clarification questions from templates (FR-SEN-09, FR-RTE-02; contracts §2.3).

P-14, Technical Design default: one template per input type, plus templates
for required groups, conflicts, and type confirmation. One question per
missing input or group (even when several analyzers need it) and one per
conflict. Input and conflict questions accept a value, "unknown", or an
assumption with a rationale.
"""

from collections.abc import Callable, Sequence

from app.models.common import ScenarioType
from app.models.routing import AnalyzerSchemaRef, InputSchemaField
from app.models.scenario import AnswerForm, Conflict, MissingInput, _Question

NONE_OF_THESE = "none_of_these"
INPUT_FORMS: tuple[AnswerForm, ...] = ("value", "unknown", "assumption")

_TYPE_HINTS = {
    "string": "text",
    "day": "a day number (Day 1 is the analysis start)",
    "integer": "a whole number",
    "inventory_units": "a whole number of inventory units",
    "receipts": "a list of {day, quantity} entries, or an explicit empty list for none",
    "packaging_profile": "units per pallet, gross kg per pallet, and pallets per container",
    "mode_selection": "a list of mode classes (air, ocean, road, rail, multimodal)",
    "currency": "an ISO 4217 currency code",
    "date": "a date (YYYY-MM-DD)",
    "json": "structured data",
}


def _group_options(schemas: Sequence[AnalyzerSchemaRef], group: str) -> dict[str, tuple[str, ...]]:
    """The ways to satisfy a required group: each option's fields, plus, for a one-field
    option with a derivation, the derivation's inputs (e.g. original_arrival_day + delay_days)."""
    options: dict[str, list[str]] = {}
    derivations: dict[str, str] = {}
    for schema in schemas:
        for field in schema.input_schema:
            if field.required_group and field.required_group.split("/")[0] == group:
                option = field.required_group.split("/")[1]
                options.setdefault(option, []).append(field.name)
                if field.derivation:
                    derivations[option] = field.derivation
    result: dict[str, tuple[str, ...]] = {}
    for option, names in options.items():
        result[option] = tuple(dict.fromkeys(names))
        if option in derivations and len(result[option]) == 1:
            result[f"{option}_derived"] = tuple(part.strip() for part in derivations[option].split("+"))
    return result


def _type_options(schemas: Sequence[AnalyzerSchemaRef], recognized_types: Sequence[ScenarioType]) -> tuple[str, ...]:
    """Registered types, then recognized types without an analyzer, then "none of these" (FR-RTE-02)."""
    registered = [str(t) for schema in schemas for t in schema.scenario_types]
    others = [str(t) for t in recognized_types if t != ScenarioType.OTHER]
    return tuple(dict.fromkeys(registered + others)) + (NONE_OF_THESE,)


def _field_prompt(field: InputSchemaField) -> str:
    unit = f" in {field.unit}" if field.unit else ""
    return f"Please provide {field.name}: {_TYPE_HINTS.get(field.type, field.type)}{unit}."


def _build_questions(
    *,
    needs_type: bool,
    missing: Sequence[MissingInput],
    conflicts: Sequence[Conflict],
    schemas: Sequence[AnalyzerSchemaRef],
    recognized_types: Sequence[ScenarioType],
    ids: Callable[[], str],
) -> tuple[_Question, ...]:
    fields = {field.name: field for schema in schemas for field in schema.input_schema}
    groups = {
        field.required_group.split("/")[0]: _group_options(schemas, field.required_group.split("/")[0])
        for field in fields.values() if field.required_group
    }
    versions = {schema.analyzer_id: schema.version for schema in schemas}

    questions: list[_Question] = []
    if needs_type:
        questions.append(_Question(
            ids(), "type_confirmation", None, "Please confirm the scenario type.",
            "Routing starts only after the scenario type is declared or confirmed (FR-RTE-02).",
            ("value",), _type_options(schemas, recognized_types),
        ))

    needed_by: dict[str, list[str]] = {}
    for item in missing:
        needed_by.setdefault(item.input_name, []).append(f"{item.analyzer_id} {versions.get(item.analyzer_id, '')}".strip())
    for name, analyzers in needed_by.items():
        reason = f"Required by {', '.join(analyzers)}"
        if name in groups:
            choices = " or ".join(" + ".join(names) if option.endswith("_derived") else ", ".join(names)
                                  for option, names in groups[name].items())
            prompt = f"Please provide the {name.replace('_', ' ')}: {choices}."
            questions.append(_Question(ids(), "required_group", name, prompt, reason, INPUT_FORMS, None))
        else:
            field = fields.get(name)
            prompt = _field_prompt(field) if field else f"Please provide {name}."
            questions.append(_Question(ids(), "input", name, prompt, reason, INPUT_FORMS, None))

    for conflict in conflicts:
        shown = "; ".join(f"{value.value!r} ({value.basis})" for value in conflict.values)
        questions.append(_Question(
            ids(), "conflict", conflict.conflict_id,
            f"{conflict.input_name} has conflicting values: {shown}. Which value is correct?",
            f"Conflicting values ({conflict.origin}); neither is used until you resolve it.",
            INPUT_FORMS, None,
        ))
    return tuple(questions)
