"""A run from effective inputs and the simulated dataset (M8 batch 8B), playing the orchestrator's part.

The scenario is facts only; the network, TCUs, carriers, climate, and the
affected shipment come from `app/data/simulated/sim-network-v1` through the
Simulated Data Adapter and the analyzer's `required_data`. It exposes the same
attributes as the TF-1 `Pipeline`, so `DossierRun` builds its dossier.
"""

from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from app.adapters.simulated import SimulatedDataAdapter
from app.analyzers.transport_disruption.inputs import compliance_request
from app.analyzers.transport_disruption.required_data import required_data
from app.analyzers.transport_disruption.run import run
from app.compliance.boundary import compliance_input_sources, compliance_results, run_compliance_request
from app.compliance.rules import COMPLIANCE_RULE_TABLE, rule_pack_table
from app.compliance.trace import compliance_trace_drafts
from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.engines.ttce.boundary import ttce_input_sources
from app.engines.ttce.rules import TTCE_RULE_TABLES
from app.interpreter.rules import DERIVATION_RULE_TABLE
from app.interpreter.trace import derivation_input_sources, derivation_trace_drafts, derived_inputs
from app.models.common import Source
from app.models.facts import Fact
from app.models.output_layout import DERIVED_INPUTS
from app.models.run_outputs import RunOutputs
from app.models.traces import TraceDraft, TraceEntry
from app.models.workspace import effective_inputs
from app.recovery.rules import RECOVERY_RULE_TABLE
from app.recovery.selection import no_candidates_cause, recommendation_draft
from app.traces.builder import Trace, build_trace
from app.traces.registry import compose_rule_versions
from tests.unit.compliance.contract_builders import CP, RECOMMENDED, RP, RULE_PACK, TP
from tests.unit.dossier.contract_builders import fact
from tests.unit.traces.test_registry import versions

DATASET = Path(__file__).resolve().parents[2] / "app" / "data" / "simulated" / "sim-network-v1"
RED_SEA = {"disruption_id": "DIS-RED-SEA", "kind": "closure", "element_id": "SEG-RED-SEA", "start_day": 1, "duration_days": 14}


@cache
def adapter() -> SimulatedDataAdapter:
    return SimulatedDataAdapter(DATASET)


def tf1_facts(**changes: Any) -> list[Fact]:
    """TF-1 V1 (spec §11.2) as scenario facts; a change replaces a fact's value, None removes it."""
    values: dict[str, tuple[Any, str | None]] = {
        "product_id": ("P-1", None), "regulatory_profile": ("gdp_cold_chain", None),
        "affected_shipment_id": ("SHIP-TF1", None), "current_node": ("ORIGIN", None), "destination_node": ("DEST", None),
        "ready_day": (1, "day"), "current_route_profile_id": ("ALT-SUEZ", None),
        "opening_inventory": (6000, "inventory_units"), "daily_demand": (500, "inventory_units_per_day"),
        "safety_stock": (1000, "inventory_units"), "scheduled_receipts": ([], "inventory_units"),
        "disruptions": ([RED_SEA], None), "season": ("spring_autumn", None), "temperature_excursions": ([], None),
    }
    for name, value in changes.items():
        if value is None:
            values.pop(name, None)
        else:
            values[name] = (value, values.get(name, (None, None))[1] if name in values else None)
    return [fact(f"f-{name}", name, value, unit) for name, (value, unit) in sorted(values.items())]


class DatasetPipeline:
    def __init__(self, facts: Sequence[Fact], unknown: Sequence[str] = ()) -> None:
        self.facts, self.rule_pack = list(facts), RULE_PACK
        self.inputs = effective_inputs(self.facts, unknown)
        self.requests = required_data(self.inputs)
        self.data = adapter().load(self.requests)
        pack = {"rule_pack_id": RULE_PACK.rule_pack_id, "rule_pack_version": RULE_PACK.rule_pack_version}
        self.versions = versions(rule_packs=[{**pack, "rule_set_version": RULE_PACK.rule_set_version}])
        self.registry = compose_rule_versions(
            (*TTCE_RULE_TABLES, CLOCK_RULE_TABLE, RECOVERY_RULE_TABLE, COMPLIANCE_RULE_TABLE, DERIVATION_RULE_TABLE,
             rule_pack_table(RULE_PACK)), versions=self.versions)
        derivations = derivation_trace_drafts(self.facts, prefix=DERIVED_INPUTS)
        fact_sources = {**derivation_input_sources(self.facts),
                        **{("fact", f.fact_id): f.source for f in self.inputs.facts}}
        self.run, self.resolved = run(self.inputs, self.data, prior=derivations, prior_sources=fact_sources,
                                      build=self.build, rule_pack=RULE_PACK, versions=self.versions)
        output = self.run.output
        self.ttce, self.planner, self.baseline_impact = output.transport_estimates, output.recovery, output.baseline_impact
        transport_sources = ttce_input_sources(self.resolved.transport) if self.resolved.transport else {}
        self.options = list(self.resolved.supply_options)
        self.compliance_request = compliance_request(self.inputs, self.data, self.resolved.transport, self.ttce,
                                                     transport_sources, RULE_PACK, self.options)
        self.compliance_kernel = run_compliance_request(self.compliance_request)
        self.sources = {**fact_sources, **self.run.input_sources, **compliance_input_sources(self.compliance_request)}
        drafts = [*derivations, *self.run.drafts,
                  *compliance_trace_drafts(self.compliance_request, self.compliance_kernel, prefix=CP, ttce_prefix=TP)]
        first = build_trace(drafts, rule_versions=self.registry, input_sources=self.sources)
        self.compliance = compliance_results(self.compliance_request, self.compliance_kernel, first.by_output_ref, prefix=CP)
        selection, self.recommended = recommendation_draft(
            self.planner, self.compliance, planner_prefix=RP, compliance_prefix=CP, output_ref=RECOMMENDED,
            empty_cause=no_candidates_cause(self.resolved.supply_option_list))
        self.trace: Trace = build_trace([*drafts, selection], rule_versions=self.registry, input_sources=self.sources)
        self.outputs = RunOutputs(derived_inputs=derived_inputs(self.facts, self.trace.by_output_ref, prefix=DERIVED_INPUTS),
                                  analyzer_output=output, compliance_results=self.compliance,
                                  recommended_candidate_id=self.recommended, recommendation_rule="highest_ranked_compliant")

    def build(self, drafts: Sequence[TraceDraft], sources: Mapping[tuple[str, str], Source]) -> Mapping[str, TraceEntry]:
        return build_trace(drafts, rule_versions=self.registry, input_sources=sources).by_output_ref

    def document(self) -> dict[str, Any]:
        return self.outputs.model_dump(mode="json")

    def failing(self) -> dict[str, set[str]]:
        return {cid: {rule for rule, r in result.rule_results.items() if not r.passed}
                for cid, result in self.compliance.items()}
