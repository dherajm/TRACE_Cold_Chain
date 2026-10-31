"""Build and validate a TF-1 dossier through the full contract pipeline (TTCE, Clock, Planner, Compliance, selection).

The scenario facts are the destination inventory the Planner reads (opening
6,000, demand 500 per day, safety stock 1,000; user-provided), plus identifiers.
"""

from typing import Any

from app.analyzers.transport_disruption.dossier import fact_claim_kinds, transport_dossier_claims
from app.dossier.builder import build_dossier
from app.dossier.validator import DossierValidation, KnownReferences, validate_dossier
from app.models.audit import AuditEntry
from app.models.common import ExtractionMethod
from app.models.common import ScenarioSubtype, ScenarioType
from app.models.dossier_document import Dossier, DossierRequest
from app.models.evidence import EvidenceRecord
from app.models.facts import Fact
from app.traces.closure import closure_resolver
from app.traces.positions import validate_run_trace
from tests.unit.compliance.contract_builders import Pipeline

NOW = "2026-10-31T09:00:00+00:00"


def fact(fact_id: str, name: str, value: Any, unit: str | None, basis: str = "user_provided",
         source: str = "user_input", **extra: Any) -> Fact:
    return Fact.model_validate({
        "fact_id": fact_id, "name": name, "value": value, "unit": unit, "basis": basis, "source": source,
        "evidence_ids": [], "extraction_method": "structured_input", "confirmation": "confirmed", "entered_by": "user-1",
        "entered_at": NOW, "derived_from": [], "supporting_inputs": [], "assumption_kind": None, "rationale": None,
        "mapping_status": "mapped", "superseded_by": None, **extra})


TF1_FACTS = [
    fact("f-product", "product_id", "P-1", None),
    fact("f-opening", "opening_inventory", 6000, "inventory_units"),
    fact("f-demand", "daily_demand", 500, "inventory_units_per_day"),
    fact("f-safety", "safety_stock", 1000, "inventory_units"),
    fact("f-receipts", "scheduled_receipts", [], "inventory_units"),
]


class DossierRun:
    def __init__(self, pipeline: Any, facts: list[Fact] | None = None,
                 evidence: list[EvidenceRecord] | None = None, acknowledgements: list[str] | None = None,
                 claim_kinds: dict[str, Any] | None = None, audit_history: list[AuditEntry] | None = None,
                 run_id: str = "run-1", variant_id: str = "var-1") -> None:
        p = self.pipeline = pipeline
        self.resolve = closure_resolver(p.trace.entries)
        claims = transport_dossier_claims(baseline_arrival=p.run.output.baseline_arrival,
                                          baseline_impact=p.baseline_impact, transport=p.ttce, recovery=p.planner,
                                          entries=p.trace.by_output_ref, resolve=self.resolve,
                                          supply_options=getattr(p, "options", ()))
        self.request = DossierRequest(
            scenario_type=ScenarioType.TRANSPORT_DISRUPTION, scenario_subtype=ScenarioSubtype.ROUTE_DISRUPTION,
            scenario_facts=facts if facts is not None else TF1_FACTS, fact_claim_kinds=fact_claim_kinds() if claim_kinds is None else claim_kinds,
            run_id=run_id, variant_id=variant_id,
            transport_estimates=p.ttce, transport_section_note=p.run.output.transport_section_note,
            baseline_arrival=p.run.output.baseline_arrival,
            baseline_impact=p.baseline_impact, recovery=p.planner, analyzer_claims=claims, compliance_results=p.compliance,
            recommended_candidate_id=p.recommended, evidence_records=evidence or [], trace=list(p.trace.entries),
            versions=p.run.output.versions,  # the versions the run recorded, dataset included
            required_acknowledgements=acknowledgements or [], audit_history=audit_history, now=NOW)
        self.dossier: Dossier = build_dossier(self.request, resolve=self.resolve)

    def known(self) -> KnownReferences:
        keys = set(self.pipeline.sources)
        facts = {i for kind, i in keys if kind == "fact"} | {f.fact_id for f in self.request.scenario_facts}
        derived = {f.fact_id for f in self.request.scenario_facts if f.extraction_method == ExtractionMethod.DERIVED}
        return KnownReferences(fact_ids=frozenset(facts), quote_ids=frozenset(i for kind, i in keys if kind == "quote"),
                               evidence_ids=frozenset(r.evidence_id for r in self.request.evidence_records),
                               derived_fact_ids=frozenset(derived))

    def validate(self, dossier: Any = None) -> DossierValidation:
        gaps = [(g.output_ref, g.reason) for g in validate_run_trace(self.pipeline.document(), self.pipeline.trace)]
        return validate_dossier(self.dossier if dossier is None else dossier, resolve=self.resolve, known=self.known(),
                                trace_gaps=gaps, recovery=self.pipeline.planner, compliance=self.pipeline.compliance)


def _versions(p: Pipeline) -> Any:
    from tests.unit.traces.test_registry import versions

    pack = p.rule_pack
    return versions(rule_packs=[{"rule_pack_id": pack.rule_pack_id, "rule_pack_version": pack.rule_pack_version,
                                 "rule_set_version": pack.rule_set_version}])
