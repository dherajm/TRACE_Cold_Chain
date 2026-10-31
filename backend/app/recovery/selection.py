"""Recommendation selection, REC-SELECT-01 (FR-DOS-04, FR-ORC-03; spec §10.7; `recovery-planner-v1`).

The highest-ranked candidate whose `compliant` is true, or `None` if no ranked
candidate is compliant. Ranking never uses compliance, and compliance never
changes a rank; the approver may still choose any compliant candidate.

The draft reads every candidate's rank (which decides the order, and which
candidates are eligible) and the `compliant` of each ranked candidate checked,
in rank order, up to and including the one selected. With no candidates at all
(EC-REC-01), the `null` recommendation reads what made the candidate set empty:
the declared supply-option list, an input of its own (D4), given by the caller
as `empty_cause`. The caller supplies the output pointer, because the
recommendation sits at the top of the run outputs.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.models.common import json_pointer
from app.models.compliance import ComplianceResult
from app.models.provenance import InputValue, SupportingInput
from app.models.recovery import PlannerResult
from app.models.traces import Inputs, TraceDraft, value_of
from app.recovery.rules import RECOVERY_PLANNER_VERSION, REC_SELECT_01


class SelectionError(ValueError):
    """A ranked candidate has no compliance result; compliance evaluates every candidate (FR-GDP-02)."""


def _ranked(planner: PlannerResult) -> list[str]:
    return [c.candidate_id for c in sorted((c for c in planner.candidates.values() if c.rank is not None),
                                           key=lambda c: c.rank or 0)]


def select_recommendation(planner: PlannerResult, compliance: Mapping[str, ComplianceResult]) -> str | None:
    for candidate_id in _ranked(planner):
        if candidate_id not in compliance:
            raise SelectionError(f"{candidate_id} has no compliance result")
        if compliance[candidate_id].compliant:
            return candidate_id
    return None


def no_candidates_cause(listed: "InputValue[Any]") -> list[SupportingInput]:
    """The read of the declared supply-option list (`PlannerRequest.supply_option_list`), a fact (D4)."""
    return [SupportingInput(ref=listed.ref, basis=listed.basis, value=value_of(listed), rule_ids=[])]


def recommendation_draft(
    planner: PlannerResult, compliance: Mapping[str, ComplianceResult], *, planner_prefix: str,
    compliance_prefix: str, output_ref: str, empty_cause: Sequence[SupportingInput] = (),
) -> tuple[TraceDraft, str | None]:
    selected = select_recommendation(planner, compliance)
    if not planner.candidates and not empty_cause:
        raise SelectionError("with no candidates the null recommendation must cite what made the set empty (D4)")
    inputs = Inputs(REC_SELECT_01)
    if not planner.candidates:
        inputs.extend(empty_cause)
    for candidate_id, candidate in sorted(planner.candidates.items()):
        inputs.output(planner_prefix + json_pointer("candidates", candidate_id, "rank"), candidate.rank)
    checked: list[str] = []
    for candidate_id in _ranked(planner):
        inputs.output(compliance_prefix + json_pointer(candidate_id, "compliant"), compliance[candidate_id].compliant)
        checked.append(candidate_id)
        if candidate_id == selected:
            break
    draft = TraceDraft(output_ref=output_ref, rule_id=REC_SELECT_01, rule_version=RECOVERY_PLANNER_VERSION,
                       inputs=inputs.items(),
                       intermediate_values={"ranked_order": _ranked(planner), "checked": checked, "selected": selected})
    return draft, selected
