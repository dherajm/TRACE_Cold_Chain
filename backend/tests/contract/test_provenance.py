"""Provenance contracts (AGENT_CONTRACTS.md §1.3; P-05 approved).

Structural rules for derived and unknown values run once per `Source` a value
may carry. `trace_workflow` is excluded: it is only for workflow-only records
with no data lineage (C-10 resolved 2026-10-31), and values reject it.
"""

import json
from typing import Annotated, Any

import pytest
from pydantic import StrictInt, ValidationError

from app.models.common import Basis, ContractModel, Day, Source
from app.models.traces import trace_id_for
from app.models.provenance import (
    InputRef,
    InputValue,
    SupportingInput,
    TracedValue,
    permitted_null_meanings,
)

ALL_SOURCES = [s for s in Source if s != Source.TRACE_WORKFLOW]  # sources a value may carry


def ref(**overrides: Any) -> dict[str, Any]:
    return {"kind": "fact", "id": "f-1", "path": None, **overrides}


def supporting(basis: str = "simulated", value: Any = 4200, **overrides: Any) -> dict[str, Any]:
    return {"ref": ref(), "basis": basis, "value": value, "rule_ids": ["R-1"], **overrides}


def traced(**overrides: Any) -> dict[str, Any]:
    """A known simulated value read from the simulated dataset (established source, contracts §1.6 item 5)."""
    return {
        "value": 12,
        "null_meaning": None,
        "unit": "day",
        "basis": "simulated",
        "source": "simulated",
        "supporting_inputs": [],
        "unknown_reason": None,
        **overrides,
    }


def derived(source: Source, **overrides: Any) -> dict[str, Any]:
    inputs = [supporting("simulated"), supporting("simulated"), supporting("user_provided")]
    defaults = {"basis_summary": {"simulated": 2, "user_provided": 1}, "supporting_inputs": inputs}
    return traced(**{**defaults, **overrides, "basis": "derived", "source": source})


def unknown(source: Source, **overrides: Any) -> dict[str, Any]:
    """U1: unknown because an evaluated input (here a closure duration) is unknown (D-E2)."""
    closure = supporting("user_provided", value="unknown")
    defaults = {"value": None, "unknown_reason": "arrival day unknown", "supporting_inputs": [closure]}
    return traced(**{**defaults, **overrides, "basis": "unknown", "source": source})


def input_value(**overrides: Any) -> dict[str, Any]:
    """A value entered directly by the user (established source, contracts §1.6 item 5)."""
    return {
        "value": 420,
        "basis": "user_provided",
        "source": "user_input",
        "ref": ref(),
        "supporting_inputs": [],
        "assumption_kind": None,
        "rationale": None,
        "evidence_ids": [],
        **overrides,
    }


# Production fields use the strict §1.2 unit types; StrictInt stands in for them here.
TV = TracedValue[StrictInt]
IV = InputValue[StrictInt]


# --- InputRef and SupportingInput --------------------------------------------


@pytest.mark.parametrize("kind", ["fact", "profile_parameter", "quote", "evidence", "run_output", "config"])
def test_input_ref_accepts_documented_kinds(kind: str) -> None:
    path = "/alternatives/ALT-1/arrival_day" if kind == "run_output" else None
    ref_id = trace_id_for(path) if path is not None else "f-1"
    assert InputRef.model_validate(ref(kind=kind, id=ref_id, path=path)).kind == kind


def test_run_output_ref_id_must_be_a_trace_id() -> None:
    # TID-1: a run_output reference names its producer by trace ID ("rt-" and 32 hex digits).
    with pytest.raises(ValidationError, match="must be a trace ID"):
        InputRef.model_validate(ref(kind="run_output", id="f-1", path="/alternatives/ALT-1/arrival_day"))


def test_run_output_ref_requires_the_producing_output_ref_as_path() -> None:
    # D-F: id is the producing trace entry's trace_id; path must equal its output_ref.
    with pytest.raises(ValidationError, match="run_output reference needs"):
        InputRef.model_validate(ref(kind="run_output", path=None))


@pytest.mark.parametrize("path", ["", "  ", "legs.0.travel_hours", "/a~2b", "/a~"])
def test_ref_path_must_be_a_json_pointer(path: str) -> None:
    # P-07: RFC 6901 JSON Pointer; the root pointer "" is not used (None means the whole record).
    with pytest.raises(ValidationError, match="JSON Pointer|must be escaped"):
        InputRef.model_validate(ref(kind="run_output", path=path))


def test_input_ref_rejects_other_kinds() -> None:
    with pytest.raises(ValidationError):
        InputRef.model_validate(ref(kind="guess"))


def test_input_ref_path_is_required_but_nullable() -> None:
    assert InputRef.model_validate(ref(path="/legs/0/travel_hours")).path == "/legs/0/travel_hours"
    data = ref()
    del data["path"]
    with pytest.raises(ValidationError):
        InputRef.model_validate(data)


@pytest.mark.parametrize("value", [4200, "EUR", True, None, [1, 2], {"a": {"b": [3]}}])
def test_supporting_input_accepts_json_values(value: Any) -> None:
    assert SupportingInput.model_validate(supporting(value=value)).value == value


@pytest.mark.parametrize("value", [4200.0, [1, 2.5], {"a": {"b": [0.1]}}])
def test_supporting_input_rejects_floats_anywhere(value: Any) -> None:
    with pytest.raises(ValidationError):
        SupportingInput.model_validate(supporting(value=value))


@pytest.mark.parametrize("field", ["ref", "basis", "value", "rule_ids"])
def test_supporting_input_fields_are_required(field: str) -> None:
    data = supporting()
    del data[field]
    with pytest.raises(ValidationError):
        SupportingInput.model_validate(data)


# --- TracedValue: known values -----------------------------------------------


def test_known_value_is_valid() -> None:
    tv = TV.model_validate(traced())
    assert tv.value == 12
    assert tv.basis is Basis.SIMULATED
    assert tv.basis_summary is None
    assert tv.trace_id is None


@pytest.mark.parametrize(
    "field", ["value", "null_meaning", "unit", "basis", "source", "supporting_inputs", "unknown_reason"]
)
def test_traced_value_required_fields_must_be_present(field: str) -> None:
    data = traced()
    del data[field]
    with pytest.raises(ValidationError):
        TV.model_validate(data)


def test_known_value_must_not_carry_null_meaning() -> None:
    with pytest.raises(ValidationError, match="null_meaning must be null"):
        TV.model_validate(traced(null_meaning="does_not_occur"))


def test_known_value_must_not_carry_unknown_reason() -> None:
    with pytest.raises(ValidationError, match="unknown_reason is allowed only"):
        TV.model_validate(traced(unknown_reason="no reason"))


def test_traced_value_type_parameter_is_enforced() -> None:
    with pytest.raises(ValidationError):
        TracedValue[Day].model_validate(traced(value=0))
    with pytest.raises(ValidationError):
        TV.model_validate(traced(value=12.0))
    assert TracedValue[Day].model_validate(traced(value=1)).value == 1


# --- TracedValue: permitted nulls (null_meaning) -----------------------------


@pytest.mark.parametrize(
    "meaning", ["does_not_occur", "unbounded", "empty_horizon", "not_needed", "not_applicable"]
)
def test_null_with_documented_meaning_is_valid(meaning: str) -> None:
    tv = TV.model_validate(traced(value=None, null_meaning=meaning))
    assert tv.value is None
    assert tv.null_meaning == meaning


def test_null_without_meaning_is_rejected() -> None:
    with pytest.raises(ValidationError, match="null_meaning is required"):
        TV.model_validate(traced(value=None))


def test_undocumented_null_meaning_is_rejected() -> None:
    with pytest.raises(ValidationError):
        TV.model_validate(traced(value=None, null_meaning="missing"))


# --- TracedValue: unknown values ---------------------------------------------


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_unknown_value_is_valid_with_reason(source: Source) -> None:
    tv = TV.model_validate(unknown(source))
    assert tv.value is None
    assert tv.basis is Basis.UNKNOWN
    assert tv.null_meaning is None


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_unknown_value_must_be_null(source: Source) -> None:
    with pytest.raises(ValidationError, match="value must be null"):
        TV.model_validate(unknown(source, value=12))


@pytest.mark.parametrize("source", ALL_SOURCES)
@pytest.mark.parametrize("reason", [None, "", "   "])
def test_unknown_value_requires_non_empty_reason(source: Source, reason: str | None) -> None:
    with pytest.raises(ValidationError, match="unknown_reason is required"):
        TV.model_validate(unknown(source, unknown_reason=reason))


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_unknown_value_must_not_carry_null_meaning(source: Source) -> None:
    with pytest.raises(ValidationError, match="null_meaning must be null when basis is 'unknown'"):
        TV.model_validate(unknown(source, null_meaning="does_not_occur"))


# --- TracedValue: derived values ---------------------------------------------


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_derived_value_with_supporting_inputs_and_summary_is_valid(source: Source) -> None:
    tv = TV.model_validate(derived(source))
    assert len(tv.supporting_inputs) == 3
    assert tv.basis_summary == {Basis.SIMULATED: 2, Basis.USER_PROVIDED: 1}


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_derived_value_requires_supporting_inputs(source: Source) -> None:
    with pytest.raises(ValidationError, match="supporting_inputs must be non-empty"):
        TV.model_validate(derived(source, supporting_inputs=[], basis_summary={}))


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_derived_value_requires_basis_summary(source: Source) -> None:
    data = derived(source)
    del data["basis_summary"]
    with pytest.raises(ValidationError, match="basis_summary is required"):
        TV.model_validate(data)


@pytest.mark.parametrize("source", ALL_SOURCES)
@pytest.mark.parametrize(
    "summary",
    [{"simulated": 3}, {"simulated": 2}, {"simulated": 2, "user_provided": 1, "derived": 0}, {"simulated": 2, "user_provided": True}],
)
def test_basis_summary_must_match_supporting_inputs(source: Source, summary: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TV.model_validate(derived(source, basis_summary=summary))


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_derived_value_may_be_null_with_meaning(source: Source) -> None:
    tv = TV.model_validate(derived(source, value=None, null_meaning="does_not_occur"))
    assert tv.null_meaning == "does_not_occur"


def test_trace_id_is_accepted_when_given() -> None:
    trace_id = trace_id_for("/baseline_impact/stockout_day")
    assert TV.model_validate(traced(trace_id=trace_id)).trace_id == trace_id


@pytest.mark.parametrize("trace_id", ["t-1", "rt-" + "0" * 31, "rt-" + "A" * 32, "tr-" + "0" * 32])
def test_trace_id_must_have_the_trace_id_format(trace_id: str) -> None:
    with pytest.raises(ValidationError):
        TV.model_validate(traced(trace_id=trace_id))


# --- Field-specific null_meaning restrictions (contracts §1.3 table) ---------


class _FieldRules(ContractModel):
    # Mirrors the shapes of rows in the contracts §1.3 table, without implementing any engine model.
    unbounded_only: Annotated[TracedValue[StrictInt], permitted_null_meanings("unbounded")]
    event_day: Annotated[TracedValue[Day], permitted_null_meanings("does_not_occur", "empty_horizon")]
    never_null: Annotated[TracedValue[StrictInt], permitted_null_meanings()]


def _field_rules(**overrides: Any) -> dict[str, Any]:
    return {"unbounded_only": traced(), "event_day": traced(), "never_null": traced(), **overrides}


def test_field_accepts_its_permitted_null_meaning() -> None:
    model = _field_rules(
        unbounded_only=traced(value=None, null_meaning="unbounded"),
        event_day=traced(value=None, null_meaning="empty_horizon"),
    )
    assert _FieldRules.model_validate(model).event_day.null_meaning == "empty_horizon"


@pytest.mark.parametrize(
    ("field", "meaning"),
    [
        ("unbounded_only", "empty_horizon"),
        ("event_day", "not_needed"),
        ("never_null", "does_not_occur"),
        ("never_null", "not_applicable"),
    ],
)
def test_field_rejects_other_null_meanings(field: str, meaning: str) -> None:
    with pytest.raises(ValidationError, match="is not permitted here"):
        _FieldRules.model_validate(_field_rules(**{field: traced(value=None, null_meaning=meaning)}))


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_never_null_field_still_allows_unknown(source: Source) -> None:
    # Unknown values are governed by basis, not by the null_meaning table.
    model = _FieldRules.model_validate(_field_rules(never_null=unknown(source)))
    assert model.never_null.basis is Basis.UNKNOWN


def test_permitted_null_meanings_rejects_undocumented_meaning() -> None:
    with pytest.raises(ValueError, match="unknown null_meaning"):
        permitted_null_meanings("missing")  # type: ignore[arg-type]


# --- InputValue --------------------------------------------------------------


def test_user_provided_input_value_is_valid() -> None:
    iv = IV.model_validate(input_value())
    assert iv.value == 420
    assert iv.source is Source.USER_INPUT


@pytest.mark.parametrize(
    "field",
    ["value", "basis", "source", "ref", "supporting_inputs", "assumption_kind", "rationale", "evidence_ids"],
)
def test_input_value_required_fields_must_be_present(field: str) -> None:
    data = input_value()
    del data[field]
    with pytest.raises(ValidationError):
        IV.model_validate(data)


def test_input_value_accepts_literal_unknown() -> None:
    assert IV.model_validate(input_value(value="unknown")).value == "unknown"


@pytest.mark.parametrize("value", ["Unknown", "", 420.0, True])
def test_input_value_rejects_other_non_integer_values(value: Any) -> None:
    with pytest.raises(ValidationError):
        IV.model_validate(input_value(value=value))


def test_input_value_type_parameter_is_enforced() -> None:
    with pytest.raises(ValidationError):
        InputValue[Day].model_validate(input_value(value=0))


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_derived_input_value_requires_supporting_inputs(source: Source) -> None:
    with pytest.raises(ValidationError, match="supporting_inputs must be non-empty"):
        IV.model_validate(input_value(basis="derived", source=source))
    iv = IV.model_validate(input_value(basis="derived", source=source, supporting_inputs=[supporting()]))
    assert len(iv.supporting_inputs) == 1


def test_ref_does_not_satisfy_supporting_inputs_for_derived() -> None:
    # contracts §1.3: `ref` identifies origin only and is not a substitute.
    with pytest.raises(ValidationError):
        IV.model_validate(input_value(basis="derived", ref=ref(kind="run_output", id=trace_id_for("/baseline_arrival"),
                                                                path="/baseline_arrival")))


def test_assumption_requires_assumption_kind() -> None:
    with pytest.raises(ValidationError, match="assumption_kind is required"):
        IV.model_validate(input_value(basis="assumption", rationale="planner estimate"))


@pytest.mark.parametrize("rationale", [None, "", "  "])
def test_user_assumption_requires_rationale(rationale: str | None) -> None:
    with pytest.raises(ValidationError, match="rationale is required"):
        IV.model_validate(input_value(basis="assumption", assumption_kind="user", rationale=rationale))


def test_user_assumption_with_rationale_is_valid() -> None:
    iv = IV.model_validate(input_value(basis="assumption", assumption_kind="user", rationale="planner estimate"))
    assert iv.rationale == "planner estimate"


def test_model_convention_assumption_needs_no_rationale() -> None:
    iv = IV.model_validate(input_value(basis="assumption", assumption_kind="model_convention"))
    assert iv.rationale is None


# --- Model conventions: extra fields, immutability, JSON ---------------------


@pytest.mark.parametrize(
    ("model", "data"),
    [
        (InputRef, ref()),
        (SupportingInput, supporting()),
        (TV, traced()),
        (IV, input_value()),
    ],
    ids=["InputRef", "SupportingInput", "TracedValue", "InputValue"],
)
def test_extra_fields_are_rejected(model: Any, data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate({**data, "confidence": 1})


@pytest.mark.parametrize(
    ("model", "data", "field", "new"),
    [
        (InputRef, ref(), "id", "other"),
        (SupportingInput, supporting(), "basis", "derived"),
        (TV, traced(), "value", 13),
        (TV, traced(), "source", "user_input"),
        (IV, input_value(), "basis", "assumption"),
    ],
    ids=["InputRef", "SupportingInput", "TracedValue.value", "TracedValue.source", "InputValue"],
)
def test_models_are_frozen(model: Any, data: dict[str, Any], field: str, new: Any) -> None:
    instance = model.model_validate(data)
    with pytest.raises(ValidationError):
        setattr(instance, field, new)


@pytest.mark.parametrize("source", ALL_SOURCES)
def test_traced_value_round_trips_through_json(source: Source) -> None:
    tv = TV.model_validate(derived(source, trace_id=trace_id_for("/alternatives/ALT-1/arrival_day")))
    dumped = tv.model_dump(mode="json")
    assert json.loads(json.dumps(dumped)) == dumped
    assert dumped["basis"] == "derived"
    assert dumped["source"] == source.value
    assert dumped["basis_summary"] == {"simulated": 2, "user_provided": 1}
    assert dumped["supporting_inputs"][0]["ref"] == {"kind": "fact", "id": "f-1", "path": None}
    assert TV.model_validate(dumped) == tv
    assert TV.model_validate_json(tv.model_dump_json()) == tv


def test_input_value_round_trips_through_json() -> None:
    iv = IV.model_validate(input_value(value="unknown", evidence_ids=["e-1"]))
    dumped = iv.model_dump(mode="json")
    assert dumped["value"] == "unknown"
    assert dumped["source"] == "user_input"
    assert IV.model_validate(dumped) == iv


# --- trace_workflow is never a value's source (C-10 resolved, D-B) ---------------


def test_traced_value_rejects_trace_workflow() -> None:
    with pytest.raises(ValidationError, match="trace_workflow is only for workflow-only records"):
        TV.model_validate(traced(source="trace_workflow"))
    with pytest.raises(ValidationError, match="trace_workflow"):
        TV.model_validate(unknown(Source.TRACE_WORKFLOW))


def test_input_value_rejects_trace_workflow() -> None:
    with pytest.raises(ValidationError, match="trace_workflow"):
        IV.model_validate(input_value(source="trace_workflow"))


# --- D-E2 (open): no contract rule yet on unknowns without supporting inputs ----


def test_unknown_from_absent_information_lists_the_inputs_read() -> None:
    # U2: no travel time was supplied for the leg; the ready day and the leg's route data were read.
    read = [supporting("user_provided", value=1), supporting("simulated", value={"from": "A", "to": "B"})]
    tv = TV.model_validate(unknown(Source.SIMULATED, supporting_inputs=read, unknown_reason="missing travel time on leg 1"))
    assert len(tv.supporting_inputs) == 2 and tv.value is None
