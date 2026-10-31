"""One recalculation run (contracts §11.5 steps 3 to 7; spec §6.6; FR-WS-04, FR-ORC-03, FR-DOS-01).

Given a variant's effective inputs (bases already set from linked evidence), it
loads the analyzer's `required_data` through the data adapter, runs the
analyzer (`run(inputs, data)`) with the run's rule registry and one trace,
evaluates every candidate with the selected rule pack, selects the
recommendation (REC-SELECT-01: the highest-ranked compliant candidate or
null), and builds and validates the dossier (every run, D5). It writes
nothing: the orchestrator persists the result in one transaction, or only the
audit of a failure.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.adapters.simulated import SimulatedDataAdapter
from app.analyzers.transport_disruption.dossier import fact_claim_kinds, transport_dossier_claims
from app.analyzers.transport_disruption.inputs import compliance_request
from app.analyzers.transport_disruption.required_data import required_data
from app.analyzers.transport_disruption.run import run
from app.compliance.boundary import compliance_input_sources, compliance_results, run_compliance_request
from app.compliance.rules import COMPLIANCE_RULE_TABLE, rule_pack_table
from app.compliance.trace import compliance_trace_drafts
from app.dossier.builder import build_dossier
from app.dossier.validator import DossierValidation, KnownReferences, validate_dossier
from app.engines.stockout.rules import CLOCK_RULE_TABLE
from app.engines.ttce.boundary import ttce_input_sources
from app.engines.ttce.rules import TTCE_RULE_TABLES
from app.interpreter.rules import DERIVATION_RULE_TABLE
from app.interpreter.trace import derivation_input_sources, derivation_trace_drafts, derived_inputs
from app.models.common import ExtractionMethod, ScenarioSubtype, ScenarioType, Source
from app.models.compliance import RulePackConfig
from app.models.dossier_document import Dossier, DossierRequest
from app.models.evidence import EvidenceRecord
from app.models.output_layout import DERIVED_INPUTS
from app.models.run_outputs import RunOutputs
from app.models.traces import TraceDraft, TraceEntry
from app.models.workspace import EffectiveInputs
from app.orchestrator.versions import run_versions
from app.recovery.rules import RECOVERY_RULE_TABLE
from app.recovery.selection import no_candidates_cause, recommendation_draft
from app.traces.builder import build_trace
from app.traces.closure import closure_resolver
from app.traces.positions import validate_run_trace
from app.traces.registry import compose_rule_versions

COMPLIANCE_PREFIX = "/compliance_results"
RECOMMENDED = "/recommended_candidate_id"
RECOVERY_PREFIX = "/analyzer_output/recovery"
TRANSPORT_PREFIX = "/analyzer_output/transport_estimates"


@dataclass(frozen=True)
class PipelineResult:
    outputs: RunOutputs
    trace: list[TraceEntry]
    dossier: Dossier
    validation: DossierValidation


def run_pipeline(
    inputs: EffectiveInputs, *, scenario_type: ScenarioType, scenario_subtype: ScenarioSubtype | None,
    adapter: SimulatedDataAdapter, rule_pack: RulePackConfig, evidence: Sequence[EvidenceRecord], run_id: str,
    variant_id: str, now: str, required_acknowledgements: Sequence[str] = (),
) -> PipelineResult:
    """Raises `RunInputsInvalid`, `TransportRunError`, or an engine precondition error when inputs cannot be mapped."""
    data = adapter.load(required_data(inputs))
    versions = run_versions(rule_pack, data.dataset_version)
    registry = compose_rule_versions(
        (*TTCE_RULE_TABLES, CLOCK_RULE_TABLE, RECOVERY_RULE_TABLE, COMPLIANCE_RULE_TABLE, DERIVATION_RULE_TABLE,
         rule_pack_table(rule_pack)), versions=versions)

    def build(drafts: Sequence[TraceDraft], sources: Mapping[tuple[str, str], Source]) -> Mapping[str, TraceEntry]:
        return build_trace(drafts, rule_versions=registry, input_sources=sources).by_output_ref

    facts = list(inputs.facts)
    derivations = derivation_trace_drafts(facts, prefix=DERIVED_INPUTS)
    fact_sources = {**derivation_input_sources(facts), **{("fact", f.fact_id): f.source for f in facts}}
    transport_run, resolved = run(inputs, data, prior=derivations, prior_sources=fact_sources, build=build,
                                  rule_pack=rule_pack, versions=versions)
    output = transport_run.output
    transport_sources = ttce_input_sources(resolved.transport) if resolved.transport else {}
    request = compliance_request(inputs, data, resolved.transport, output.transport_estimates, transport_sources,
                                 rule_pack, resolved.supply_options)
    kernel = run_compliance_request(request)
    sources = {**fact_sources, **transport_run.input_sources, **compliance_input_sources(request)}
    drafts = [*derivations, *transport_run.drafts,
              *compliance_trace_drafts(request, kernel, prefix=COMPLIANCE_PREFIX, ttce_prefix=TRANSPORT_PREFIX)]
    first = build_trace(drafts, rule_versions=registry, input_sources=sources)
    compliance = compliance_results(request, kernel, first.by_output_ref, prefix=COMPLIANCE_PREFIX)
    selection, recommended = recommendation_draft(
        output.recovery, compliance, planner_prefix=RECOVERY_PREFIX, compliance_prefix=COMPLIANCE_PREFIX,
        output_ref=RECOMMENDED, empty_cause=no_candidates_cause(resolved.supply_option_list))
    trace = build_trace([*drafts, selection], rule_versions=registry, input_sources=sources)
    outputs = RunOutputs(derived_inputs=derived_inputs(facts, trace.by_output_ref, prefix=DERIVED_INPUTS),
                         analyzer_output=output, compliance_results=compliance, recommended_candidate_id=recommended,
                         recommendation_rule="highest_ranked_compliant")

    resolve = closure_resolver(trace.entries)
    claims = transport_dossier_claims(baseline_arrival=output.baseline_arrival, baseline_impact=output.baseline_impact,
                                      transport=output.transport_estimates, recovery=output.recovery,
                                      entries=trace.by_output_ref, resolve=resolve,
                                      supply_options=resolved.supply_options)
    dossier_request = DossierRequest(
        scenario_type=scenario_type, scenario_subtype=scenario_subtype, scenario_facts=facts,
        fact_claim_kinds=fact_claim_kinds(), run_id=run_id, variant_id=variant_id,
        transport_estimates=output.transport_estimates, transport_section_note=output.transport_section_note,
        baseline_arrival=output.baseline_arrival, baseline_impact=output.baseline_impact, recovery=output.recovery,
        analyzer_claims=claims, compliance_results=compliance, recommended_candidate_id=recommended,
        evidence_records=list(evidence), trace=list(trace.entries), versions=output.versions,
        required_acknowledgements=list(required_acknowledgements), audit_history=None, now=now)
    dossier = build_dossier(dossier_request, resolve=resolve)
    known = KnownReferences(
        fact_ids=frozenset({i for kind, i in sources if kind == "fact"} | {f.fact_id for f in facts}),
        quote_ids=frozenset(i for kind, i in sources if kind == "quote"),
        evidence_ids=frozenset(r.evidence_id for r in evidence),
        derived_fact_ids=frozenset(f.fact_id for f in facts if f.extraction_method == ExtractionMethod.DERIVED))
    gaps = [(g.output_ref, g.reason) for g in validate_run_trace(outputs.model_dump(mode="json"), trace)]
    validation = validate_dossier(dossier, resolve=resolve, known=known, trace_gaps=gaps, recovery=output.recovery,
                                  compliance=compliance)
    return PipelineResult(outputs=outputs, trace=list(trace.entries), dossier=dossier, validation=validation)

