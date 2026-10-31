"""The full TF-1 contract path: derivations, the `transport_disruption` run, Compliance, and the recommendation.

The analyzer part is the production composition (`run_transport`, M8 batch 8A);
this builder plays the orchestrator's part: it supplies the run's rule registry
and trace builder, adds compliance and the recommendation, and assembles
`RunOutputs` with the run's one trace.

Compliance subjects are built from the lifted TTCE request, the TTCE contract
result, and the fixture's compliance data. Reference records (TCUs, carriers,
nodes, climate) are simulated profile parameters; the excursions, shipment
flags, and regulatory profile are facts. `changes` edits the fixture data for
a test (for example a TCU range or a carrier flag); `sources` sets record sources.
"""

import copy
import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.analyzers.transport_disruption.run import TransportRunInputs, run_transport
from app.compliance.boundary import compliance_input_sources, compliance_results, run_compliance_request
from app.compliance.rules import COMPLIANCE_RULE_TABLE, rule_pack_table
from app.compliance.trace import compliance_trace_drafts
from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.engines.ttce.boundary import ttce_input_sources
from app.engines.ttce.inputs import _TtceRequest
from app.engines.ttce.rules import TTCE_RULE_TABLES
from app.interpreter.rules import DERIVATION_RULE_TABLE
from app.interpreter.trace import derivation_input_sources, derivation_trace_drafts, derived_inputs
from app.models.common import Basis, Source
from app.models.compliance import ComplianceRequest, RulePackConfig
from app.models.facts import Fact
from app.models.output_layout import DERIVED_INPUTS
from app.models.provenance import InputRef, InputValue, propagate_source
from app.models.run_outputs import RulePackSelection, RunOutputs
from app.models.traces import TraceDraft, TraceEntry, placeholder_from
from app.recovery.rules import RECOVERY_RULE_TABLE
from app.recovery.selection import recommendation_draft
from app.traces.builder import Trace, build_trace
from app.traces.registry import compose_rule_versions
from tests.regression.tf1_network import RULE_PACK_FILE, _raw
from tests.unit.engines.ttce.contract_builders import lift
from tests.unit.traces.test_registry import versions

TP, RP, CP, RECOMMENDED = "/analyzer_output/transport_estimates", "/analyzer_output/recovery", "/compliance_results", \
    "/recommended_candidate_id"
RULE_PACK = RulePackConfig.model_validate(json.loads(RULE_PACK_FILE.read_text()))


def iv(value: Any, kind: str, ref_id: str, path: str | None, source: Source) -> dict[str, Any]:
    basis = "simulated" if source == Source.SIMULATED else "user_provided"
    return {"value": value, "basis": basis, "source": source.value, "ref": {"kind": kind, "id": ref_id, "path": path},
            "supporting_inputs": [], "assumption_kind": None, "rationale": None, "evidence_ids": []}


def record(ref_id: str, source: Source) -> dict[str, Any]:
    return {"ref": {"kind": "profile_parameter", "id": ref_id, "path": None},
            "basis": "simulated" if source == Source.SIMULATED else "user_provided", "source": source.value}


class Pipeline:
    def __init__(self, kernel_request: _TtceRequest, *, changes: dict[str, Any] | None = None,
                 sources: dict[str, Source] | None = None, ambient_overrides: dict[str, tuple[Any, Any]] | None = None,
                 excursions: list[dict[str, Any]] | None = None, flags: dict[str, Any] | None = None,
                 rule_pack: RulePackConfig = RULE_PACK, facts: list[Fact] | None = None) -> None:
        self.facts = list(facts or [])  # the scenario's facts; derived ones are traced by SEN-DER-01
        self.sources_given = dict(sources or {})
        self.ttce_request = lift(kernel_request, self.sources_given)
        self.ttce_sources = ttce_input_sources(self.ttce_request)
        self.rule_pack = rule_pack
        pack = {"rule_pack_id": rule_pack.rule_pack_id, "rule_pack_version": rule_pack.rule_pack_version}
        self.versions = versions(rule_packs=[{**pack, "rule_set_version": rule_pack.rule_set_version}])
        self.registry = compose_rule_versions(
            (*TTCE_RULE_TABLES, CLOCK_RULE_TABLE, RECOVERY_RULE_TABLE, COMPLIANCE_RULE_TABLE, DERIVATION_RULE_TABLE,
             rule_pack_table(rule_pack)), versions=self.versions)

        derivations = derivation_trace_drafts(self.facts, prefix=DERIVED_INPUTS)
        fact_sources = derivation_input_sources(self.facts)
        self.run = run_transport(
            TransportRunInputs(transport=self.ttce_request, direct_arrival=None, opening_inventory=_fact(6000, "f-opening"),
                               daily_demand=_fact(500, "f-demand"), safety_stock=_fact(1000, "f-safety"),
                               scheduled_receipts=[], supply_option_list=_fact([], "f-supply_options"),
                               supply_options=[], rule_pack_selection=[RulePackSelection(**pack)],
                               versions=self.versions),
            prior=derivations, prior_sources=fact_sources, build=self.build)
        output = self.run.output
        assert output.transport_estimates is not None
        self.ttce, self.planner, self.baseline_impact = output.transport_estimates, output.recovery, output.baseline_impact

        data = copy.deepcopy(_raw()["compliance"])
        for path, value in (changes or {}).items():
            node = data
            *parents, leaf = path.split("/")
            for parent in parents:
                node = node[parent]
            node[leaf] = value
        self.compliance_request = ComplianceRequest.model_validate({
            "regulatory_profile": iv("gdp_cold_chain", "fact", "f-regulatory_profile", None, self.src("f-regulatory_profile")),
            "rule_pack_config": rule_pack.model_dump(mode="json"),
            "candidates": [self.subject(profile, data, ambient_overrides or {}, excursions or [], flags or {})
                           for profile in self.ttce_request.route_profiles],
            "supply_options": [],
        })
        self.compliance_kernel = run_compliance_request(self.compliance_request)
        self.sources = {**fact_sources, **self.run.input_sources, **compliance_input_sources(self.compliance_request)}
        drafts = [*derivations, *self.run.drafts,
                  *compliance_trace_drafts(self.compliance_request, self.compliance_kernel, prefix=CP, ttce_prefix=TP)]
        first = build_trace(drafts, rule_versions=self.registry, input_sources=self.sources)
        self.compliance = compliance_results(self.compliance_request, self.compliance_kernel, first.by_output_ref, prefix=CP)
        selection, self.recommended = recommendation_draft(self.planner, self.compliance, planner_prefix=RP,
                                                           compliance_prefix=CP, output_ref=RECOMMENDED)
        self.trace: Trace = build_trace([*drafts, selection], rule_versions=self.registry, input_sources=self.sources)
        self.derived_inputs = derived_inputs(self.facts, self.trace.by_output_ref, prefix=DERIVED_INPUTS)
        self.outputs = RunOutputs(derived_inputs=self.derived_inputs, analyzer_output=output,
                                  compliance_results=self.compliance, recommended_candidate_id=self.recommended,
                                  recommendation_rule="highest_ranked_compliant")

    def build(self, drafts: Sequence[TraceDraft], sources: Mapping[tuple[str, str], Source]) -> Mapping[str, TraceEntry]:
        """The orchestrator's part: entries for every draft so far, with this run's rule registry."""
        return build_trace(drafts, rule_versions=self.registry, input_sources=sources).by_output_ref

    def src(self, ref_id: str) -> Source:
        return self.sources_given.get(ref_id, Source.SIMULATED)

    def subject(self, profile: Any, data: dict[str, Any], ambient: dict[str, tuple[Any, Any]],
                excursions: list[dict[str, Any]], flags: dict[str, Any]) -> dict[str, Any]:
        estimate = self.ttce.alternatives[profile.profile_id]
        climate = data["climate"][data["season"]]
        legs = []
        for index, leg in enumerate(profile.legs, start=1):
            tcu = data["tcus"].get(leg.tcu_id) if leg.tcu_id else None
            override = leg.segment_id in ambient
            low, high = ambient[leg.segment_id] if override else climate[leg.segment_id]
            climate_id = f"f-ambient-{leg.segment_id}" if override else f"climate-{data['season']}"
            kind, path = ("fact", None) if override else ("profile_parameter", f"/{leg.segment_id}")
            legs.append({
                "leg_index": index,
                "tcu": None if tcu is None else {
                    **record(leg.tcu_id, self.src(leg.tcu_id)), "tcu_id": leg.tcu_id,
                    "product_min_c": tcu["product"][0], "product_max_c": tcu["product"][1],
                    "ambient_min_c": tcu["ambient"][0], "ambient_max_c": tcu["ambient"][1],
                    "validated_duration_hours": tcu["validated_duration_hours"], "monitoring": tcu["monitoring"]},
                "carrier": {**record(leg.carrier_id, self.src(leg.carrier_id)), "carrier_id": leg.carrier_id,
                            "qualified": data["carriers"].get(leg.carrier_id)},
                "arrival_node": {**record(leg.to_node, self.src(leg.to_node)), "node_id": leg.to_node,
                                 "gdp_authorized": leg.to_node in data["gdp_authorized_nodes"]},
                "handling_hours": leg.arrival_handling_hours.model_dump(mode="json"),
                "expected_ambient_min_c": iv(low, kind, climate_id, None if path is None else path + "/min_c",
                                             Source.USER_INPUT if override else self.src(climate_id)),
                "expected_ambient_max_c": iv(high, kind, climate_id, None if path is None else path + "/max_c",
                                             Source.USER_INPUT if override else self.src(climate_id)),
            })
        tcus = list(dict.fromkeys(leg.tcu_id for leg in profile.legs if leg.tcu_id))
        if estimate.tcu_usage:
            usage = {tcu: estimate.tcu_usage[tcu].model_dump(mode="json") for tcu in tcus}
        else:  # excluded: never estimated, so its TCU usage is not applicable, caused by the exclusion
            cause = list(estimate.arrival_day.supporting_inputs)
            source = propagate_source(self.ttce_sources[(c.ref.kind, c.ref.id)] for c in cause)
            usage = {tcu: placeholder_from(cause, source=source, unit="hours").model_dump(mode="json") for tcu in tcus}
        shipment = data["shipment"]
        return {
            "candidate_id": profile.profile_id, "route_profile": profile.model_dump(mode="json"), "legs": legs,
            "tcu_usage": usage,
            "excursions": iv(excursions, "fact", "f-excursions", None, self.src("f-excursions")),
            "shipment_released": iv(flags.get("released", shipment["released"]), "fact", "f-shipment", "/released",
                                    self.src("f-shipment")),
            "shipment_batch_traceable": iv(flags.get("batch_traceable", shipment["batch_traceable"]), "fact",
                                           "f-shipment", "/batch_traceable", self.src("f-shipment")),
        }

    def document(self) -> dict[str, Any]:
        return self.outputs.model_dump(mode="json")

    def failing(self) -> dict[str, set[str]]:
        return {cid: {rule for rule, r in result.rule_results.items() if not r.passed}
                for cid, result in self.compliance.items()}


def _fact(value: Any, ref_id: str) -> "InputValue[Any]":
    return InputValue(value=value, basis=Basis.USER_PROVIDED, source=Source.USER_INPUT,
                      ref=InputRef(kind="fact", id=ref_id, path=None), supporting_inputs=[], assumption_kind=None,
                      rationale=None, evidence_ids=[])
