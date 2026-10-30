"""Usable facts, conflicts, and missing inputs (FR-SEN-08, FR-SEN-11, FR-SEN-13; contracts §2.5).

A fact is usable for an input when it is active (not superseded), confirmed,
and mapped, and the user has not answered "unknown" for that input. After a
user resolves a conflict, only their answer is usable for that input.

Two usable facts with different values for one input are a conflict; neither
is used, and a question asks which is right. Equal values are no conflict.
"""

from collections.abc import Callable, Iterable, Sequence

from app.models.common import Confirmation, ExtractionMethod, Id
from app.models.provenance import InputRef
from app.models.routing import AnalyzerSchemaRef, CoverageAssessment, InputSchemaField
from app.models.scenario import (
    Conflict,
    ConflictOrigin,
    ConflictValue,
    MissingInput,
    MissingReason,
    _Fact,
    _usable_facts,
)


_usable = _usable_facts  # the shared rule in app.models.scenario


def _origin(facts: Sequence[_Fact]) -> ConflictOrigin:
    methods = {fact.extraction_method for fact in facts}
    if ExtractionMethod.DERIVED in methods:
        return "derived_vs_direct"
    return "adapter_vs_user"


def _find_conflicts(
    facts: Sequence[_Fact], answered_unknown: Iterable[str], resolved: Iterable[str], ids: Callable[[], str]
) -> list[Conflict]:
    """Every input whose usable facts disagree (FR-SEN-11, FR-SEN-13)."""
    conflicts = []
    names = list(dict.fromkeys(fact.name for fact in facts))
    for name in names:
        usable = _usable(facts, name, answered_unknown, resolved)
        if len({repr(fact.value) for fact in usable}) > 1:
            conflicts.append(Conflict(
                conflict_id=Id(ids()),
                input_name=name,
                values=[
                    ConflictValue(value=fact.value, basis=fact.basis, ref=InputRef(kind="fact", id=Id(fact.fact_id), path=None))
                    for fact in usable
                ],
                origin=_origin(usable),
            ))
    return conflicts


def _has_accepted(field: InputSchemaField, usable: Sequence[_Fact]) -> bool:
    return any(fact.basis in field.accepted_bases for fact in usable)


def _field_reason(
    field: InputSchemaField, facts: Sequence[_Fact], answered_unknown: Iterable[str], resolved: Iterable[str]
) -> MissingReason | None:
    """Why a field is missing, or None when a usable fact with an accepted basis exists."""
    if field.name in answered_unknown:
        return "answered_unknown"
    usable = _usable(facts, field.name, answered_unknown, resolved)
    if _has_accepted(field, usable):
        return None
    if usable:
        return "unaccepted_basis"
    proposed = [f for f in facts if f.name == field.name and f.superseded_by is None and f.confirmation == Confirmation.PROPOSED]
    return "unconfirmed_proposal" if proposed else "missing"


def _find_missing_inputs(
    schemas: Sequence[AnalyzerSchemaRef],
    facts: Sequence[_Fact],
    answered_unknown: Sequence[str],
    resolved: Sequence[str],
    conflicted: set[str],
) -> list[MissingInput]:
    """Required inputs and required groups that no usable fact satisfies (FR-SEN-08).

    Conflicted inputs are not listed here; their conflict question covers them.
    """
    missing: list[MissingInput] = []
    for schema in schemas:
        groups: dict[str, dict[str, list[InputSchemaField]]] = {}
        for field in schema.input_schema:
            if field.required_group:
                group, option = field.required_group.split("/")
                groups.setdefault(group, {}).setdefault(option, []).append(field)
            elif field.required and field.name not in conflicted:
                reason = _field_reason(field, facts, answered_unknown, resolved)
                if reason is not None:
                    missing.append(MissingInput(input_name=field.name, analyzer_id=schema.analyzer_id, reason=reason))
        for group, options in groups.items():
            satisfied = any(
                all(f.name not in conflicted and _field_reason(f, facts, answered_unknown, resolved) is None for f in fields)
                for fields in options.values()
            )
            members_conflicted = any(f.name in conflicted for fields in options.values() for f in fields)
            if not satisfied and not members_conflicted:
                reason: MissingReason = "answered_unknown" if group in answered_unknown else "missing"
                missing.append(MissingInput(input_name=group, analyzer_id=schema.analyzer_id, reason=reason))
    return missing


def _merge_findings(
    missing: list[MissingInput], conflicts: list[Conflict], findings: Sequence[CoverageAssessment]
) -> tuple[list[MissingInput], list[Conflict]]:
    """Add analyzer-detected gaps and conflicts (architecture ADR-29) without duplicates."""
    seen = {(m.input_name, m.analyzer_id) for m in missing}
    for finding in findings:
        for item in finding.missing_inputs:
            if (item.input_name, item.analyzer_id) not in seen:
                seen.add((item.input_name, item.analyzer_id))
                missing.append(item)
        conflicts.extend(c for c in finding.conflicts if c.conflict_id not in {x.conflict_id for x in conflicts})
    return missing, conflicts
