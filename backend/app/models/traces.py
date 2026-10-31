"""Calculation trace entries (AGENT_CONTRACTS.md §10.4; FR-TRC-01; C-10 and C-08 resolved).

`source` is propagated from `inputs` (spec §7.1). It cannot be recomputed here,
because `SupportingInput` refers to its input records rather than copying their
source; the component that records the entry computes it with
`propagate_source`. Run-output references between entries are resolved in
`app.traces.closure`.
"""

from typing import Annotated, Self

from pydantic import Field, model_validator

from app.models.common import ContractModel, Id, Source
from app.models.provenance import IntegerJsonValue, SupportingInput, reject_workflow_source

NonEmptyStr = Annotated[str, Field(min_length=1, pattern=r"\S")]


class TraceEntry(ContractModel):
    trace_id: Id
    source: Source
    output_ref: NonEmptyStr  # dot path (P-07, Technical Design default)
    rule_id: NonEmptyStr  # TT-, TC-, TQ-, CLK-, REC-RANK-, REC-SELECT-, or GDP- rule
    rule_version: NonEmptyStr
    inputs: list[SupportingInput]
    intermediate_values: dict[str, IntegerJsonValue]

    @model_validator(mode="after")
    def _source_has_data_lineage(self) -> Self:
        reject_workflow_source(self.source)
        return self

