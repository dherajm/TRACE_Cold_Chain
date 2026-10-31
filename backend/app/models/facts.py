"""Fact contract (AGENT_CONTRACTS.md §1.7; spec §7.3; C-10 source rules, spec §7.1).

`derived_from` (parent fact IDs) and `supporting_inputs` (values, bases, and
rule IDs) are separate requirements: `extraction_method = "derived"` needs the
first, `basis = "derived"` needs the second.
"""

from typing import Literal, Self

from pydantic import model_validator

from app.models.common import AssumptionKind, Basis, Confirmation, ContractModel, ExtractionMethod, Id, Source, UtcTimestamp
from app.models.provenance import IntegerJsonValue, SupportingInput, reject_workflow_source


class Fact(ContractModel):
    fact_id: Id
    name: str
    value: IntegerJsonValue
    unit: str | None  # P-06
    basis: Basis
    source: Source
    evidence_ids: list[Id]
    extraction_method: ExtractionMethod
    confirmation: Confirmation
    entered_by: Id  # session user ID, or a component name for adapter and derived facts
    entered_at: UtcTimestamp
    derived_from: list[Id]
    supporting_inputs: list[SupportingInput]
    assumption_kind: AssumptionKind | None
    rationale: str | None
    mapping_status: Literal["mapped", "unmapped"]  # P-09
    superseded_by: Id | None  # architecture ADR-30

    @model_validator(mode="after")
    def _check_provenance(self) -> Self:
        reject_workflow_source(self.source)
        if self.extraction_method == ExtractionMethod.DERIVED and not self.derived_from:
            raise ValueError("a derived fact must list the facts it was derived from")
        if self.basis == Basis.DERIVED and not self.supporting_inputs:
            raise ValueError("supporting_inputs must be non-empty when basis is 'derived'")
        if self.basis == Basis.ASSUMPTION:
            if self.assumption_kind is None:
                raise ValueError("assumption_kind is required when basis is 'assumption'")
            if self.assumption_kind == AssumptionKind.USER and (not self.rationale or not self.rationale.strip()):
                raise ValueError("rationale is required for a user assumption")
        return self
