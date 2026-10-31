"""Dossier material claims (AGENT_CONTRACTS.md §10.4; spec §7.7; P-51 and D-F resolved 2026-10-31).

Checked here, on the record alone:
- with a value: `basis`, `source`, and `supporting_inputs` equal the value's,
  and the value's trace entry is referenced;
- a derived claim has supporting inputs and trace references (FR-DOS-02, FR-API-20);
- every fact, evidence, and quote ID in the claim's own inputs is referenced;
- each reference list is in Unicode code-point order without duplicates, and
  there is at least one reference.

The transitive part of the reference closure needs the run's trace entries and
is checked by `app.traces.closure` with `app.dossier.validator`. Atomicity (one
material assertion per claim) cannot be read from text; the Dossier Builder
guarantees it. `kind` is one of the eight spec §7.7 kinds (P-40, resolved).
"""

from typing import Annotated, Self

from pydantic import AfterValidator, Field, Strict, model_validator

from app.models.common import Basis, ClaimKind, ContractModel, Id, Source, TraceId
from app.models.provenance import IntegerJsonValue, SupportingInput, TracedValue, reject_workflow_source

CLAIM_SECTIONS = (1, 3, 4, 5, 6, 7)  # spec §7.7: material claims appear in sections 1 and 3-7


def _check_section(section: int) -> int:
    if section not in CLAIM_SECTIONS:
        raise ValueError(f"material claims belong to sections {list(CLAIM_SECTIONS)}")
    return section


ClaimSection = Annotated[int, Strict(), AfterValidator(_check_section)]

_REF_KINDS = {"fact": "fact_ids", "evidence": "evidence_ids", "quote": "quote_ids"}


def _check_sorted_unique(name: str, ids: list[str]) -> None:
    if ids != sorted(set(ids)):
        raise ValueError(f"{name} must be in Unicode code-point order without duplicates")


class ClaimReferences(ContractModel):
    fact_ids: list[Id]
    evidence_ids: list[Id]
    quote_ids: list[Id]
    trace_ids: list[TraceId]

    @model_validator(mode="after")
    def _deterministic_order(self) -> Self:
        for name in ("fact_ids", "evidence_ids", "quote_ids", "trace_ids"):
            _check_sorted_unique(name, getattr(self, name))
        return self

    def is_empty(self) -> bool:
        return not (self.fact_ids or self.evidence_ids or self.quote_ids or self.trace_ids)


class MaterialClaim(ContractModel):
    claim_id: Id
    section: ClaimSection
    kind: ClaimKind  # spec §7.7 (P-40)
    text: Annotated[str, Field(min_length=1, pattern=r"\S")]
    value: TracedValue[IntegerJsonValue] | None
    basis: Basis
    supporting_inputs: list[SupportingInput]
    source: Source
    references: ClaimReferences

    @model_validator(mode="after")
    def _check_provenance(self) -> Self:
        reject_workflow_source(self.source)
        if self.value is not None:
            if self.basis != self.value.basis:
                raise ValueError("a claim with a value must have the value's basis")
            if self.source != self.value.source:
                raise ValueError("a claim with a value must have the value's source")
            if self.supporting_inputs != self.value.supporting_inputs:
                raise ValueError("a claim with a value must have the value's supporting_inputs")
            if self.value.trace_id is not None and self.value.trace_id not in self.references.trace_ids:
                raise ValueError("the value's trace entry must be referenced")
        if self.basis == Basis.DERIVED:
            if not self.supporting_inputs:
                raise ValueError("a derived claim needs supporting_inputs")
            if not self.references.trace_ids:
                raise ValueError("a derived claim must reference trace entries")
        for item in self.supporting_inputs:
            field = _REF_KINDS.get(item.ref.kind)
            if field is not None and item.ref.id not in getattr(self.references, field):
                raise ValueError(f"{item.ref.kind} {item.ref.id!r} is an input but not referenced")
        if self.references.is_empty():
            raise ValueError("a claim needs at least one reference")
        return self
