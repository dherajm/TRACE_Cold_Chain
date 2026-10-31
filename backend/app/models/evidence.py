"""Evidence record contract (AGENT_CONTRACTS.md §9.3; spec §7.4; CLAUDE.md §8.2).

`source` is established: `user_input` for client submissions and `simulated`
for simulated-adapter records (contracts §1.6 item 5). Simulated evidence is
never verified.
"""

from typing import Annotated, Self

from pydantic import Field, model_validator

from app.models.common import ContractModel, EvidenceSourceType, Id, Source, UtcTimestamp, VerificationStatus
from app.models.provenance import IntegerJsonValue, reject_workflow_source

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]


class EvidenceClaim(ContractModel):
    statement: NonBlank
    field: str | None
    value: IntegerJsonValue | None
    unit: str | None


class EvidenceRecord(ContractModel):
    evidence_id: Id
    source_type: EvidenceSourceType
    source_reference: NonBlank
    locator: str | None
    locator_unavailable_reason: str | None
    published_at: UtcTimestamp | None  # never defaulted (EC-EVD-03)
    observed_at: UtcTimestamp | None
    retrieved_at: UtcTimestamp | None
    claims: Annotated[list[EvidenceClaim], Field(min_length=1)]
    excerpt: str | None
    limitations: NonBlank
    supersedes: Id | None
    verification_status: VerificationStatus
    verified_by: Id | None
    verified_at: UtcTimestamp | None
    recorded_by: str
    recorded_at: UtcTimestamp
    source: Source

    @model_validator(mode="after")
    def _check_rules(self) -> Self:
        reject_workflow_source(self.source)
        if self.locator is None and not (self.locator_unavailable_reason or "").strip():
            raise ValueError("locator_unavailable_reason is required when locator is null (FR-EVD-02)")
        if self.source not in (Source.USER_INPUT, Source.SIMULATED):
            raise ValueError("evidence comes only from users (user_input) or the simulated adapter (simulated)")
        if (self.source == Source.SIMULATED) != (self.verification_status == VerificationStatus.SIMULATED):
            raise ValueError("verification_status is 'simulated' exactly for simulated-adapter evidence")
        stamps = (self.verified_by, self.verified_at)
        if self.verification_status == VerificationStatus.HUMAN_VERIFIED:
            if None in stamps:
                raise ValueError("a human_verified record needs verified_by and verified_at (FR-EVD-04)")
        elif stamps != (None, None):
            raise ValueError("verified_by and verified_at are set only on a human_verified record")
        return self
