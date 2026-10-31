"""Analyzer schema and coverage records (spec §6.4, §6.5; AGENT_CONTRACTS.md §3).

These carry no `source` field, so they are final contract models. Records
that do need `source` (`RoutingDecision`, `CoverageReport`) are private
structures in `app.router` until C-10 is decided. `AnalyzerRegistration` waits
for the control catalog (M8).

A `required_group` (P-17, Technical Design default) is written
`"<group>/<option>"`: the group is satisfied when every field of any one
option is present, e.g. `current_plan_arrival/direct` (`new_arrival_day`) or
`current_plan_arrival/route_plan` (four route-plan fields).
"""

import re
from collections.abc import Mapping
from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from app.models.common import Basis, ContractModel, CoverageResult, ModeClass, ScenarioSubtype, ScenarioType
from app.models.provenance import IntegerJsonValue
from app.models.scenario import Conflict, MissingInput


class InputSchemaField(ContractModel):
    name: str
    type: str  # vocabulary: `value_problem` below (P-16)
    unit: str | None  # vocabulary P-06
    required: bool
    required_group: Annotated[str, Field(pattern=r"^[a-z_]+/[a-z_]+$")] | None
    accepted_bases: list[Basis]
    derivation: str | None  # "<input> + <input>" (FR-SEN-11)
    allows_unknown: bool


class AnalyzerSchemaRef(ContractModel):
    analyzer_id: str
    version: str
    scenario_types: list[ScenarioType]
    subtypes: list[ScenarioSubtype]
    input_schema: list[InputSchemaField]


class CoverageAssessment(ContractModel):
    analyzer_id: str
    analyzer_version: str
    result: CoverageResult
    reasons: list[str]
    missing_inputs: list[MissingInput]
    conflicts: list[Conflict]


# --- Value checks against an input schema field (P-16 vocabulary; shared by intake and workspace edits) ---

_JSON = TypeAdapter(IntegerJsonValue)


def is_int(value: object, minimum: int | None = None) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and (minimum is None or value >= minimum)


def is_json(value: object) -> bool:
    try:
        _JSON.validate_python(value)
    except ValidationError:
        return False
    return True


def value_problem(field: InputSchemaField, value: object) -> str | None:
    """Type check against the schema (P-16 vocabulary); None when the value is valid."""
    if value == "unknown" and field.allows_unknown:
        return None  # an accepted answer, kept as a fact so a result can cite it (D3)
    kind = field.type
    if kind == "string":
        ok = isinstance(value, str) and bool(value.strip())
    elif kind == "day":
        ok = is_int(value, 1)
    elif kind == "integer":
        ok = is_int(value)
    elif kind == "inventory_units":
        ok = is_int(value, 0)
    elif kind == "receipts":
        ok = isinstance(value, list) and all(
            isinstance(r, Mapping) and set(r) == {"day", "quantity"} and is_int(r["day"], 1) and is_int(r["quantity"], 0)
            for r in value
        )
    elif kind == "packaging_profile":
        keys = {"units_per_pallet", "gross_kg_per_pallet", "pallets_per_container"}
        ok = isinstance(value, Mapping) and set(value) == keys and all(is_int(value[k], 1) for k in keys)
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
        ok = is_json(value)
    else:
        raise ValueError(f"schema field {field.name} has unknown type {kind!r}")
    return None if ok else f"{field.name} must be {kind}"


# --- Workspace controls (contracts §3.3 `ControlDefinition`, `EvaluatedControl`; spec §10.9; FR-WS-11, FR-WS-12) ---


class ControlDefinition(ContractModel):
    control_id: Annotated[str, Field(min_length=1)]
    label: Annotated[str, Field(min_length=1)]
    sets: list[str]  # input names (P-32)
    dependent_outputs: list[str]  # rule IDs, or JSON Pointers for positions without keys (D-1)
    mvp_status: Literal["supported", "deferred", "unsupported"]
    status_label: str | None  # e.g. "Deferred: tariff analyzer not implemented"


class EvaluatedControl(ControlDefinition):
    enabled: bool
    disabled_reason: str | None  # given exactly when disabled
    element_scope: dict[str, bool] | None  # per-element enablement (capacity and weather), or None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.enabled == (self.disabled_reason is not None):
            raise ValueError("a disabled control gives its reason, an enabled one none (FR-WS-12)")
        if self.enabled and not self.dependent_outputs:
            raise ValueError("an enabled control declares at least one dependent output (AC-42)")
        if self.mvp_status != "supported" and self.enabled:
            raise ValueError("a deferred or unsupported control is never enabled (FR-WS-11)")
        return self
