"""Scenario records (spec §7.3; AGENT_CONTRACTS.md §1.7, §2).

Contract models: `MissingInput`, `ConflictValue`, and `Conflict` carry no
`source` field, so they are final (names marked † in the contracts).

Private structures: `_Fact`, `_TypeSuggestion`, `_Question`, and `_Scenario`.
Their contract counterparts need a required `source`, whose value for derived
facts, scenarios, and questions is undecided (C-10). Until then they are plain
dataclasses shared by the interpreter, router, and analyzers, and must not be
serialized, persisted, or passed across a component boundary (Technical
Design §5.3). `_Fact` has no `source` field; the established assignments
(user input → `user_input`, adapter → `simulated`) follow from its
`extraction_method`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

from app.models.common import (
    AssumptionKind,
    Basis,
    Confirmation,
    ContractModel,
    ExtractionMethod,
    Id,
    ScenarioSubtype,
    ScenarioType,
    TypeStatus,
)
from app.models.provenance import InputRef, IntegerJsonValue

MissingReason = Literal["missing", "unconfirmed_proposal", "unaccepted_basis", "answered_unknown"]
ConflictOrigin = Literal["derived_vs_direct", "adapter_vs_user", "analyzer_finding"]
AnswerForm = Literal["value", "unknown", "assumption"]
QuestionTarget = Literal["input", "required_group", "conflict", "type_confirmation", "analyzer_choice"]


class MissingInput(ContractModel):
    input_name: str  # an input name, or a required group (P-17)
    analyzer_id: str
    reason: MissingReason


class ConflictValue(ContractModel):
    value: IntegerJsonValue
    basis: Basis
    ref: InputRef


class Conflict(ContractModel):
    conflict_id: Id
    input_name: str
    values: list[ConflictValue]
    origin: ConflictOrigin


@dataclass(frozen=True)
class _Fact:
    fact_id: str
    name: str
    value: Any  # JSON without floats
    unit: str | None
    basis: Basis
    evidence_ids: tuple[str, ...]
    extraction_method: ExtractionMethod
    confirmation: Confirmation
    entered_by: str
    entered_at: str
    mapping_status: Literal["mapped", "unmapped"]  # P-09
    derived_from: tuple[str, ...] = ()  # parent fact IDs when derived
    derivation: str | None = None  # the schema derivation rule when derived (FR-SEN-11)
    assumption_kind: AssumptionKind | None = None
    rationale: str | None = None
    # Append-only facts (architecture ADR-30): the superseding fact's ID, or
    # "withdrawn" for a derived fact whose operands no longer apply.
    superseded_by: str | None = None


@dataclass(frozen=True)
class _TypeSuggestion:
    scenario_type: ScenarioType
    subtype: ScenarioSubtype | None
    matched_keywords: tuple[str, ...]


@dataclass(frozen=True)
class _Question:
    question_id: str
    target: QuestionTarget
    target_ref: str | None  # input name, group name, or conflict ID
    prompt: str
    reason: str
    accepted_answer_forms: tuple[AnswerForm, ...]
    options: tuple[str, ...] | None  # type and analyzer-choice questions


@dataclass(frozen=True)
class _Scenario:
    scenario_id: str
    description: str | None  # verbatim; never parsed for instructions (FR-SEN-02)
    scenario_type: ScenarioType | None
    scenario_subtype: ScenarioSubtype | None
    type_status: TypeStatus
    type_suggestions: tuple[_TypeSuggestion, ...]
    facts: tuple[_Fact, ...]  # including superseded facts and adapter facts
    answered_unknown: tuple[str, ...]  # inputs the user answered "unknown" (FR-SEN-10)
    resolved_inputs: tuple[str, ...]  # inputs whose conflict a user resolved; that answer wins
    missing_inputs: tuple[MissingInput, ...]
    conflicts: tuple[Conflict, ...]
    clarification_questions: tuple[_Question, ...]
    dataset_ref: dict[str, str] | None  # P-12; resolved by the adapter in the orchestrator

    def active_facts(self) -> tuple[_Fact, ...]:
        return tuple(fact for fact in self.facts if fact.superseded_by is None)

    def usable_facts(self, name: str) -> list[_Fact]:
        return _usable_facts(self.facts, name, self.answered_unknown, self.resolved_inputs)


def _usable_facts(facts: Iterable[_Fact], name: str, answered_unknown: Iterable[str], resolved: Iterable[str]) -> list[_Fact]:
    """The facts calculations may use for an input; the one rule shared by the interpreter and analyzers.

    Usable means active (not superseded), confirmed, and mapped, for an input the
    user has not answered "unknown". After a user resolves a conflict on an
    input, only their clarification answer is usable for it.
    """
    if name in answered_unknown:
        return []
    usable = [
        fact for fact in facts
        if fact.name == name and fact.superseded_by is None
        and fact.confirmation == Confirmation.CONFIRMED and fact.mapping_status == "mapped"
    ]
    if name in resolved:
        usable = [fact for fact in usable if fact.extraction_method == ExtractionMethod.CLARIFICATION_ANSWER]
    return usable
