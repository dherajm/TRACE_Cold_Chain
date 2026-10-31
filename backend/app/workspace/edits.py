"""Input edits and effective inputs (contracts §8.4, §8.5; FR-WS-03, FR-WS-05, FR-WS-11 to FR-WS-15; M8 batch 8D).

`validate_edits` checks every edit against contracts §8.5 and, when all pass,
returns the variant with its new overrides and its effective inputs. Any error
leaves the variant and its current run unchanged (FR-WS-05): nothing is
stored. An edit names an input (P-32), which an enabled control must set.

- the baseline variant is immutable: `VARIANT_LOCKED` (P-33, 409);
- the decision variant after approval: `VARIANT_LOCKED` (FR-WS-15, 409);
- an input no supported control sets: `CONTROL_UNSUPPORTED` for deferred or
  unsupported controls (tariff, exchange rates), never stored (FR-WS-11);
- an input whose controls are all disabled: `CONTROL_DISABLED`, with the reason;
- a required input set to "unknown": `REQUIRED_INPUT_UNKNOWN` (FR-WS-13);
- an assumption without a rationale: `ASSUMPTION_RATIONALE_REQUIRED`;
- a type, unit, or range error: `FIELD_INVALID` (FR-WS-05);
- a capacity restriction on an element without a capacity-delay table, or
  weather on one without a weather-delay table: `DELAY_TABLE_MISSING`; weather
  whose table lacks the (mode, condition) entry is accepted (EC-TTC-13);
- a list member without its fields (a disruption, a weather condition):
  `FIELD_INVALID`; a candidate option whose ID repeats another option's or a
  route profile's: `CANDIDATE_ID_CONFLICT` (CID-1); a quote, rate override,
  or exclusion naming a route profile, leg, or cost item the dataset does not
  have, a season without climate data, or an ambient override on an element
  that is not a segment or whose minimum is above its maximum: `FIELD_INVALID`;
- an empty edit list: `FIELD_INVALID`;
- edits that leave the route plan's current profile not serving the origin and
  destination, not selected, or excluded: `FIELD_INVALID` naming the conflict
  (EC-WS-13; owner decision 2026-11-01 for exclusion).

An accepted edit becomes a `workspace_edit` fact, `user_provided`, or
`assumption` (a user assumption with its rationale) when marked so; it may
link evidence (FR-WS-03). A variant has one override per input.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.models.common import (
    AssumptionKind,
    Basis,
    Confirmation,
    DecisionState,
    ExtractionMethod,
    Id,
    Source,
    changed,
)
from app.models.errors import ContractError
from app.models.facts import Fact
from app.models.provenance import InputRef, SupportingInput, propagate_source
from app.models.reference import ReferenceData
from app.models.routing import EvaluatedControl, InputSchemaField, value_problem
from app.models.workspace import EffectiveInputs, InputEdit, Variant, effective_inputs
from app.workspace.variants import FIELD_INVALID, LOCKED_STATES, VARIANT_LOCKED

CONTROL_DISABLED = "CONTROL_DISABLED"
CONTROL_UNSUPPORTED = "CONTROL_UNSUPPORTED"
REQUIRED_INPUT_UNKNOWN = "REQUIRED_INPUT_UNKNOWN"
ASSUMPTION_RATIONALE_REQUIRED = "ASSUMPTION_RATIONALE_REQUIRED"
DELAY_TABLE_MISSING = "DELAY_TABLE_MISSING"
DOSSIER_INVALID = "DOSSIER_INVALID"
CANDIDATE_ID_CONFLICT = "CANDIDATE_ID_CONFLICT"
MEMBER_FIELDS = {"disruptions": ("disruption_id", "kind", "element_id", "start_day", "duration_days"),
                 "weather_conditions": ("element_id", "condition_code", "start_day", "duration_days")}
SEN_DER_01 = "SEN-DER-01"  # the interpreter's derivation rule (FR-SEN-11), applied again when an operand is edited
INTERPRETER = "scenario_interpreter"  # the entered_by of interpreter-derived facts


def resolve_effective_inputs(baseline: Sequence[Fact], overrides: Sequence[Fact], unknown_inputs: Sequence[str] = (),
                             *, input_schema: Sequence[InputSchemaField] = (), ids: Callable[[], str] | None = None,
                             now: str | None = None) -> EffectiveInputs:
    """The baseline facts, with each override replacing the baseline fact of the same input (contracts §8.4).

    A derived fact whose operand was overridden is recomputed as its schema derivation (FR-SEN-11), the way
    the interpreter derives it: the sum of the operands' facts, citing each under SEN-DER-01. When an operand
    is unknown or not an integer, the stale derived fact is dropped and the input is missing.
    """
    replaced = {fact.name for fact in overrides}
    facts = [*[fact for fact in baseline if fact.name not in replaced], *overrides]
    for field in input_schema:
        if field.derivation is None or field.name in replaced:
            continue
        operands = [name.strip() for name in field.derivation.split("+")]
        derived = [f for f in facts if f.name == field.name and f.extraction_method == ExtractionMethod.DERIVED]
        if not derived or not replaced & set(operands):
            continue
        facts = [f for f in facts if f not in derived]
        parents = [next((f for f in facts if f.name == name), None) for name in operands]
        if all(p is not None and isinstance(p.value, int) and not isinstance(p.value, bool) for p in parents):
            assert ids is not None and now is not None, "re-deriving needs IDs and the time"
            facts.append(_derived(field, [p for p in parents if p is not None], ids, now))
    return effective_inputs(facts, [name for name in unknown_inputs if name not in replaced])


def _derived(field: InputSchemaField, parents: Sequence[Fact], ids: Callable[[], str], now: str) -> Fact:
    return Fact(fact_id=Id(ids()), name=field.name, value=sum(p.value for p in parents), unit=field.unit,  # type: ignore[misc]
                basis=Basis.DERIVED, source=propagate_source(p.source for p in parents), evidence_ids=[],
                extraction_method=ExtractionMethod.DERIVED, confirmation=Confirmation.CONFIRMED, entered_by=Id(INTERPRETER),
                entered_at=now, derived_from=[Id(p.fact_id) for p in parents],
                supporting_inputs=[SupportingInput(ref=InputRef(kind="fact", id=p.fact_id, path=None), basis=p.basis,
                                                   value=p.value, rule_ids=[SEN_DER_01]) for p in parents],
                assumption_kind=None, rationale=None, mapping_status="mapped", superseded_by=None)


def _error(code: str, field: str | None, message: str) -> ContractError:
    return ContractError(code=code, field=field, message=message)


def _check_edit(edit: InputEdit, index: int, controls: Sequence[EvaluatedControl],
                fields: Mapping[str, InputSchemaField], data: ReferenceData) -> list[ContractError]:
    where = f"edits.{index}.{edit.input_name}"
    setting = [c for c in controls if edit.input_name in c.sets]
    supported = [c for c in setting if c.mvp_status == "supported"]
    if not supported:
        if setting:
            label = setting[0].status_label or setting[0].mvp_status
            return [_error(CONTROL_UNSUPPORTED, where, f"{label}; the value is not stored or used (FR-WS-11)")]
        return [_error(FIELD_INVALID, where, "no workspace control sets this input")]
    enabled = [c for c in supported if c.enabled]
    if not enabled:
        return [_error(CONTROL_DISABLED, where, f"{supported[0].label} is disabled: {supported[0].disabled_reason}")]
    if edit.as_assumption and not (edit.rationale and edit.rationale.strip()):
        return [_error(ASSUMPTION_RATIONALE_REQUIRED, where, "an assumption needs a rationale (FR-WS-03)")]
    field = fields.get(edit.input_name)
    if field is None:
        return [_error(FIELD_INVALID, where, "not an input of this analyzer")]
    if edit.value == "unknown" and (field.required or (field.required_group and not field.allows_unknown)):
        return [_error(REQUIRED_INPUT_UNKNOWN, where,
                       "a required input cannot be unknown; use the clarification flow (FR-WS-13)")]
    if edit.unit != field.unit:
        return [_error(FIELD_INVALID, where, f"{field.name} takes unit {field.unit!r}, not {edit.unit!r}")]
    if (problem := value_problem(field, edit.value)) is not None:
        return [_error(FIELD_INVALID, where, problem)]
    if edit.input_name in MEMBER_FIELDS and isinstance(edit.value, list):
        for i, member in enumerate(edit.value):
            if not isinstance(member, Mapping) or not set(MEMBER_FIELDS[edit.input_name]) <= set(member):
                return [_error(FIELD_INVALID, f"{where}/{i}", f"needs {list(MEMBER_FIELDS[edit.input_name])}")]
    if edit.input_name == "candidate_options":
        return _check_option_ids(edit.value, where, data)
    if (problem := _reference_problem(edit, data)) is not None:
        return [_error(FIELD_INVALID, where, problem)]
    if edit.input_name == "disruptions":
        return _check_delay_tables(edit.value, where, enabled, data, "capacity_restriction", "capacity_delay_table")
    if edit.input_name == "weather_conditions":
        return _check_delay_tables(edit.value, where, enabled, data, None, "weather_delay_table")
    return []


def _check_delay_tables(value: Any, where: str, enabled: Sequence[EvaluatedControl], data: ReferenceData,
                        kind: str | None, table: str) -> list[ContractError]:
    """FR-TTC-05: a capacity restriction needs a capacity-delay table; weather needs a weather-delay table."""
    if not isinstance(value, list):
        return [_error(FIELD_INVALID, where, "must be a list")]
    elements = {e.element_id: e for e in [*data.nodes, *data.segments]}
    errors = []
    for i, member in enumerate(value):
        if not isinstance(member, Mapping) or "element_id" not in member:
            errors.append(_error(FIELD_INVALID, f"{where}/{i}", "must be an object with element_id"))
            continue
        if kind is not None and member.get("kind") != kind:
            continue  # a closure applies to any network element
        element = elements.get(member["element_id"])
        if element is None:
            errors.append(_error(FIELD_INVALID, f"{where}/{i}", f"{member['element_id']} is not a network element"))
        elif getattr(element, table) is None:
            name = "capacity" if kind else "weather"
            errors.append(_error(DELAY_TABLE_MISSING, f"{where}/{i}",
                                 f"No {name}-delay table for {member['element_id']} (FR-TTC-05)"))
    return errors


def _reference_problem(edit: InputEdit, data: ReferenceData) -> str | None:
    """Every route profile, leg, cost item, and season an edit names must exist in the reference data."""
    profiles = {p.profile_id: p for p in data.route_profiles}
    value = edit.value
    if edit.input_name == "season":
        seasons = sorted({c.season for c in data.climate_profiles})
        return None if value in seasons else f"no climate data for season {value!r}; seasons: {seasons}"
    if edit.input_name == "ambient_overrides":
        segments = {s.element_id for s in data.segments}
        if not isinstance(value, list):
            return "must be a list"
        for i, member in enumerate(value):
            if not (isinstance(member, Mapping) and member.get("element_id") in segments):
                return f"/{i}: ambient overrides apply to a leg's segment; {member!r} names none"
            low, high = member.get("min_c"), member.get("max_c")
            if not all(isinstance(t, int) and not isinstance(t, bool) for t in (low, high)) or low > high:  # type: ignore[operator]
                return f"/{i}: min_c and max_c are integer °C with min_c ≤ max_c"
        return None
    if edit.input_name == "excluded_profile_ids":
        unknown = [p for p in value if p not in profiles] if isinstance(value, list) else ["(not a list)"]
        return f"unknown route profiles {unknown}" if unknown else None
    if edit.input_name not in ("quotes", "rate_overrides"):
        return None
    if not isinstance(value, list) or not all(isinstance(m, Mapping) for m in value):
        return "must be a list of objects"
    for i, member in enumerate(value):
        profile = profiles.get(member.get("profile_id"))  # type: ignore[arg-type]
        if profile is None:
            return f"/{i}: unknown route profile {member.get('profile_id')!r}"
        if edit.input_name == "rate_overrides" and not (member.get("leg_index") is None and member.get("code") == "change_fee"):
            leg = member.get("leg_index")
            if not isinstance(leg, int) or isinstance(leg, bool) or not 1 <= leg <= len(profile.legs):
                return f"/{i}: {profile.profile_id} has no leg {leg!r}"
            if member.get("code") not in {item.code for item in profile.legs[leg - 1].cost_items}:
                return f"/{i}: leg {leg} of {profile.profile_id} has no cost item {member.get('code')!r}"
    return None


def _check_option_ids(value: Any, where: str, data: ReferenceData) -> list[ContractError]:
    """CID-1: option IDs are unique and never a route profile's ID."""
    if not isinstance(value, list) or not all(isinstance(o, Mapping) and isinstance(o.get("option_id"), str) for o in value):
        return [_error(FIELD_INVALID, where, "a list of options, each with an option_id")]
    ids = [o["option_id"] for o in value]
    taken = {p.profile_id for p in data.route_profiles}
    clashes = sorted({i for i in ids if ids.count(i) > 1 or i in taken})
    return [_error(CANDIDATE_ID_CONFLICT, where, f"candidate IDs must be unique: {clashes} (CID-1)")] if clashes else []


def _check_current_plan(inputs: EffectiveInputs, data: ReferenceData) -> list[ContractError]:
    """EC-WS-13 and the exclusion decision: the route plan's current profile must serve, be selected, not excluded."""
    current = inputs.get("current_node")
    if current is None:
        return []
    plan, destination = inputs.get("current_route_profile_id"), inputs.get("destination_node")
    profile = next((p for p in data.route_profiles if plan is not None and p.profile_id == plan.value), None)
    if profile is None or destination is None or (profile.origin_node, profile.destination_node) != (
            current.value, destination.value):
        return [_error(FIELD_INVALID, "current_route_profile_id",
                       "the current plan's route profile does not serve the origin and destination, and no "
                       "replacement current plan or direct arrival is given (EC-WS-13)")]
    modes, excluded = inputs.get("mode_selection"), inputs.get("excluded_profile_ids")
    if modes is not None and isinstance(modes.value, list) and profile.mode_class.value not in modes.value:
        return [_error(FIELD_INVALID, "mode_selection",
                       f"the current plan {profile.profile_id} ({profile.mode_class.value}) would not be estimated")]
    if excluded is not None and isinstance(excluded.value, list) and profile.profile_id in excluded.value:
        return [_error(FIELD_INVALID, "excluded_profile_ids", f"the current plan {profile.profile_id} cannot be excluded")]
    return []


def validate_edits(
    variant: Variant, edits: Sequence[InputEdit], *, controls: Sequence[EvaluatedControl], data: ReferenceData,
    input_schema: Sequence[InputSchemaField], decision_variant_id: str, decision_state: DecisionState | None,
    baseline: EffectiveInputs, ids: Callable[[], str], actor: str, now: str,
) -> tuple[Variant, EffectiveInputs] | list[ContractError]:
    if variant.is_baseline:
        return [_error(VARIANT_LOCKED, "variant_id", "the baseline variant is immutable; create a variant to edit (P-33)")]
    if variant.variant_id == decision_variant_id and decision_state in LOCKED_STATES:
        return [_error(VARIANT_LOCKED, "variant_id", "the decision variant is locked after approval (FR-WS-15)")]
    if not edits:
        return [_error(FIELD_INVALID, "edits", "no edits")]
    fields = {field.name: field for field in input_schema}
    errors = [error for index, edit in enumerate(edits) for error in _check_edit(edit, index, controls, fields, data)]
    names = [edit.input_name for edit in edits]
    if len(names) != len(set(names)):
        errors.append(_error(FIELD_INVALID, "edits", "each input is edited at most once per request"))
    if errors:
        return errors
    edited = {edit.input_name: _override(edit, ids, actor, now) for edit in edits}
    overrides = [*[f for f in variant.input_overrides if f.name not in edited], *edited.values()]
    inputs = resolve_effective_inputs(baseline.facts, overrides, baseline.unknown_inputs, input_schema=input_schema,
                                      ids=ids, now=now)
    if conflict := _check_current_plan(inputs, data):
        return conflict
    return changed(variant, input_overrides=sorted(overrides, key=lambda f: f.name)), inputs


def _override(edit: InputEdit, ids: Callable[[], str], actor: str, now: str) -> Fact:
    return Fact(fact_id=Id(ids()), name=edit.input_name, value=edit.value, unit=edit.unit,
                basis=Basis.ASSUMPTION if edit.as_assumption else Basis.USER_PROVIDED, source=Source.USER_INPUT,
                evidence_ids=list(edit.evidence_ids), extraction_method=ExtractionMethod.WORKSPACE_EDIT,
                confirmation=Confirmation.CONFIRMED, entered_by=Id(actor), entered_at=now, derived_from=[],
                supporting_inputs=[], assumption_kind=AssumptionKind.USER if edit.as_assumption else None,
                rationale=edit.rationale if edit.as_assumption else None, mapping_status="mapped", superseded_by=None)


def run_rejected(valid: bool) -> ContractError | None:
    """FR-WS-14: an edit whose dossier fails validation is rejected, and the caller keeps the previous variant."""
    return None if valid else _error(DOSSIER_INVALID, "dossier", "the resulting dossier fails validation (FR-WS-14)")

