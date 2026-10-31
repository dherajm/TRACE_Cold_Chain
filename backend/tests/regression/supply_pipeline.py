"""The contract path for a scenario without a route plan: derivations, the `transport_disruption` run, Compliance, and
the recommendation (owner decisions D1, D2, D4).

Like `tests.unit.compliance.contract_builders.Pipeline` (TF-1), it plays the
orchestrator's part: it supplies the rule registry and trace builder, evaluates
the declared supply options for compliance, selects the recommendation, and
assembles `RunOutputs` with the run's one trace. It exposes the same attributes,
so `tests.unit.dossier.contract_builders.DossierRun` builds its dossier.

The insulin options come from `tests/fixtures/insulin_options.json`. The
insulin fixture is a structured scenario input (spec §11.1), so its options are
scenario facts with simulated basis and source (D1: one fact per option); an
adapter option would be a `profile_parameter` record. The inventory facts and
the direct arrival are user input.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.analyzers.transport_disruption.run import TransportRunInputs, run_transport
from app.compliance.boundary import compliance_input_sources, compliance_results, run_compliance_request
from app.compliance.rules import COMPLIANCE_RULE_TABLE, rule_pack_table
from app.compliance.trace import compliance_trace_drafts
from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.engines.ttce.rules import TTCE_RULE_TABLES
from app.interpreter.rules import DERIVATION_RULE_TABLE
from app.interpreter.trace import derivation_input_sources, derivation_trace_drafts, derived_inputs
from app.models.common import Basis, Source
from app.models.compliance import ComplianceRequest, RulePackConfig
from app.models.facts import Fact
from app.models.output_layout import DERIVED_INPUTS, derived_input
from app.models.provenance import InputRef, InputValue
from app.models.run_outputs import RulePackSelection, RunOutputs
from app.models.supply import SupplyOption
from app.models.traces import TraceDraft, TraceEntry, trace_id_for
from app.recovery.rules import RECOVERY_RULE_TABLE
from app.recovery.selection import no_candidates_cause, recommendation_draft
from app.traces.builder import Trace, build_trace
from app.traces.registry import compose_rule_versions
from tests.unit.compliance.contract_builders import CP, RECOMMENDED, RP, RULE_PACK, TP, _fact, iv
from tests.unit.traces.test_registry import versions

OPTIONS_FILE = Path(__file__).resolve().parents[1] / "fixtures" / "insulin_options.json"


def insulin_option_data() -> list[dict[str, Any]]:
    return json.loads(OPTIONS_FILE.read_text())["options"]  # type: ignore[no-any-return]


def supply_options(data: Sequence[Mapping[str, Any]], source: Source = Source.SIMULATED,
                   kind: str = "fact") -> list[SupplyOption]:
    """One record per option (D1): a scenario fact by default, or an adapter `profile_parameter`."""
    basis = "simulated" if source == Source.SIMULATED else "user_provided"
    return [SupplyOption.model_validate({**option, "ref": {"kind": kind, "id": option["option_id"], "path": None},
                                         "basis": basis, "source": source.value}) for option in data]


class SupplyPipeline:
    """One run without a route plan. `arrival` is a direct day, "unknown", or None to read the derived input."""

    def __init__(self, *, options: Sequence[SupplyOption], inventory: tuple[int, int, int], arrival: Any = None,
                 facts: Sequence[Fact] = (), rule_pack: RulePackConfig = RULE_PACK) -> None:
        self.facts, self.rule_pack, self.options = list(facts), rule_pack, list(options)
        pack = {"rule_pack_id": rule_pack.rule_pack_id, "rule_pack_version": rule_pack.rule_pack_version}
        self.versions = versions(rule_packs=[{**pack, "rule_set_version": rule_pack.rule_set_version}])
        self.registry = compose_rule_versions(
            (*TTCE_RULE_TABLES, CLOCK_RULE_TABLE, RECOVERY_RULE_TABLE, COMPLIANCE_RULE_TABLE, DERIVATION_RULE_TABLE,
             rule_pack_table(rule_pack)), versions=self.versions)

        derivations = derivation_trace_drafts(self.facts, prefix=DERIVED_INPUTS)
        fact_sources = derivation_input_sources(self.facts)
        if arrival is None:  # the derived input, read through its SEN-DER-01 output (FR-SEN-11)
            pointer = derived_input("new_arrival_day")
            value = derived_inputs(self.facts, self.build(derivations, fact_sources), prefix=DERIVED_INPUTS)["new_arrival_day"]
            direct: InputValue[Any] = InputValue(
                value=value.value, basis=Basis.DERIVED, source=value.source,
                ref=InputRef(kind="run_output", id=trace_id_for(pointer), path=pointer),
                supporting_inputs=value.supporting_inputs, assumption_kind=None, rationale=None, evidence_ids=[])
        else:
            direct = _fact(arrival, "f-arrival")
            fact_sources = {**fact_sources, ("fact", "f-arrival"): Source.USER_INPUT}
        opening, demand, safety = inventory
        self.supply_list = _fact([o.option_id for o in self.options], "f-supply_options")
        self.run = run_transport(
            TransportRunInputs(transport=None, direct_arrival=direct, opening_inventory=_fact(opening, "f-opening"),
                               daily_demand=_fact(demand, "f-demand"), safety_stock=_fact(safety, "f-safety"),
                               scheduled_receipts=[], supply_option_list=self.supply_list, supply_options=self.options,
                               rule_pack_selection=[RulePackSelection(**pack)], versions=self.versions),
            prior=derivations, prior_sources=fact_sources, build=self.build)
        output = self.run.output
        self.ttce, self.planner, self.baseline_impact = output.transport_estimates, output.recovery, output.baseline_impact

        self.compliance_request = ComplianceRequest.model_validate({
            "regulatory_profile": iv("gdp_cold_chain", "fact", "f-regulatory_profile", None, Source.USER_INPUT),
            "rule_pack_config": rule_pack.model_dump(mode="json"), "candidates": [],
            "supply_options": [o.model_dump(mode="json") for o in self.options]})
        self.compliance_kernel = run_compliance_request(self.compliance_request)
        self.sources = {**fact_sources, **self.run.input_sources, **compliance_input_sources(self.compliance_request)}
        drafts = [*derivations, *self.run.drafts,
                  *compliance_trace_drafts(self.compliance_request, self.compliance_kernel, prefix=CP, ttce_prefix=TP)]
        first = build_trace(drafts, rule_versions=self.registry, input_sources=self.sources)
        self.compliance = compliance_results(self.compliance_request, self.compliance_kernel, first.by_output_ref, prefix=CP)
        selection, self.recommended = recommendation_draft(self.planner, self.compliance, planner_prefix=RP,
                                                           compliance_prefix=CP, output_ref=RECOMMENDED,
                                                           empty_cause=no_candidates_cause(self.supply_list))
        self.trace: Trace = build_trace([*drafts, selection], rule_versions=self.registry, input_sources=self.sources)
        self.derived_inputs = derived_inputs(self.facts, self.trace.by_output_ref, prefix=DERIVED_INPUTS)
        self.outputs = RunOutputs(derived_inputs=self.derived_inputs, analyzer_output=output,
                                  compliance_results=self.compliance, recommended_candidate_id=self.recommended,
                                  recommendation_rule="highest_ranked_compliant")

    def build(self, drafts: Sequence[TraceDraft], sources: Mapping[tuple[str, str], Source]) -> Mapping[str, TraceEntry]:
        return build_trace(drafts, rule_versions=self.registry, input_sources=sources).by_output_ref

    def document(self) -> dict[str, Any]:
        return self.outputs.model_dump(mode="json")

    def failing(self) -> dict[str, set[str]]:
        return {cid: {rule for rule, r in result.rule_results.items() if not r.passed}
                for cid, result in self.compliance.items()}


def insulin(**changes: Any) -> SupplyPipeline:
    """The insulin fixture (spec §11.1): opening 4,200, demand 420, safety stock 840, arrival Day 12, options A to C."""
    return SupplyPipeline(**{"options": supply_options(insulin_option_data()), "inventory": (4200, 420, 840),
                             "arrival": 12, **changes})
