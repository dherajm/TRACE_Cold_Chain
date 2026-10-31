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

from typing import Annotated

from pydantic import Field

from app.models.common import Basis, ContractModel, CoverageResult, ScenarioSubtype, ScenarioType
from app.models.scenario import Conflict, MissingInput


class InputSchemaField(ContractModel):
    name: str
    type: str  # vocabulary in app.interpreter.intake (P-16)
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
