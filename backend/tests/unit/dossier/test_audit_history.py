"""Section 10, audit history (owner decision D6, 2026-11-01; contracts §11.7; FR-AUD-02; ADR-09B).

Section 10 is rendered from the decision's audit entries, has no claims, and is
outside the hash: adding or re-rendering it never changes `dossier_version`.
"""

from functools import cache
from typing import Any

import pytest
from pydantic import ValidationError

from app.dossier.builder import AUDIT_ROW_FIELDS, AuditHistoryInvalid, audit_section, with_audit_history
from app.models.audit import AuditEntry
from tests.regression.tf1_network import tf1_v1_request
from tests.unit.compliance.contract_builders import Pipeline
from tests.unit.dossier.contract_builders import DossierRun


@cache
def v1() -> DossierRun:
    return DossierRun(Pipeline(tf1_v1_request()))


def entry(audit_id: int, decision_id: str | None = "DEC-1", **changes: Any) -> AuditEntry:
    return AuditEntry.model_validate({
        "audit_id": audit_id, "timestamp": "2026-11-01T09:00:00+00:00", "decision_id": decision_id,
        "actor": "orchestrator", "action": "run_pipeline", "previous_state": "COMPLIANCE_CHECKED",
        "new_state": "PENDING_APPROVAL", "input_summary": "run run-1", "output_summary": "dossier valid",
        "rule_set_version": None, "analyzer_id": "transport_disruption", "analyzer_version": None,
        "variant_id": "var-1", "run_id": "run-1", "dossier_version": None, "source": "trace_workflow",
        "authoritative": None, "model_name": None, **changes})


def test_without_an_audit_log_section_10_is_not_available() -> None:
    section = v1().dossier.sections[9]
    assert (section.number, section.available, section.claims) == (10, False, [])
    assert v1().validate().valid


def test_entries_are_shown_in_order_without_claims() -> None:
    entries = [entry(1, new_state="RECEIVED", previous_state=None), entry(2), entry(5, dossier_version="a" * 64)]
    shown = with_audit_history(v1().dossier, entries, decision_id="DEC-1")
    section = shown.sections[9]
    assert section.available and section.claims == []
    assert section.content["decision_id"] == "DEC-1"
    rows = section.content["entries"]
    assert [r["audit_id"] for r in rows] == [1, 2, 5]  # type: ignore[index]
    assert set(rows[0]) == set(AUDIT_ROW_FIELDS)  # type: ignore[index]
    assert rows[2]["dossier_version"] == "a" * 64 and rows[0]["previous_state"] is None  # type: ignore[index]


def test_section_10_never_changes_the_version() -> None:
    shown = with_audit_history(v1().dossier, [entry(1), entry(2)], decision_id="DEC-1")
    assert shown.dossier_version == v1().dossier.dossier_version
    built_with = DossierRun(v1().pipeline, audit_history=[entry(1), entry(2)])
    assert built_with.dossier.dossier_version == v1().dossier.dossier_version
    assert built_with.dossier.sections[9].available and built_with.validate().valid
    assert shown.sections[:9] == v1().dossier.sections[:9]


def test_an_empty_log_says_so() -> None:
    section = with_audit_history(v1().dossier, [], decision_id="DEC-1").sections[9]
    assert not section.available and "no entries" in (section.not_available_reason or "")


@pytest.mark.parametrize("entries", [
    [entry(1), entry(2, decision_id="DEC-2")],  # another decision's entry
    [entry(1), entry(2, decision_id=None)],  # an event without a decision
    [entry(2), entry(1)],  # out of order
    [entry(1), entry(1)],  # not strictly increasing
])
def test_wrong_decision_or_order_is_refused(entries: list[AuditEntry]) -> None:
    with pytest.raises(AuditHistoryInvalid):
        with_audit_history(v1().dossier, entries, decision_id="DEC-1")


def test_the_decision_id_comes_from_the_entries_when_not_given() -> None:
    assert audit_section([entry(1), entry(2)]).content["decision_id"] == "DEC-1"
    with pytest.raises(AuditHistoryInvalid):
        audit_section([entry(1, decision_id=None)])


def test_audit_entry_model_rules() -> None:
    with pytest.raises(ValidationError):
        entry(0)  # audit IDs are sequential from 1
    with pytest.raises(ValidationError):
        entry(1, source="sap_genai_hub", authoritative=True, model_name="m")  # FR-AUD-06
    with pytest.raises(ValidationError):
        entry(1, timestamp="2026-11-01T09:00:00")  # UTC offset required
    assert entry(1, source="sap_genai_hub", authoritative=False, model_name="template").authoritative is False
