"""Variant comparison (FR-WS-07; contracts §8.6; AC-41; M8 batch 8E).

Two to four runs, one per variant, side by side: the inputs whose effective
values differ, and per candidate its arrival, transit, cost, compliance, rank,
and status; each run's baseline inventory metrics, recommendation, and
`dossier_version`. A request outside 2 to 4 distinct variants is `FIELD_INVALID`.
"""

from collections.abc import Sequence
from typing import Any

from app.models.common import Id
from app.models.errors import ContractError
from app.models.output_layout import by_code_point
from app.models.workspace import CandidateComparison, CandidateRow, ComparisonView, InputDifference, Run


def _candidate(run: Run, cid: str) -> CandidateComparison:
    outputs = run.outputs
    candidate = outputs.analyzer_output.recovery.candidates[cid]
    transport = outputs.analyzer_output.transport_estimates
    estimate = transport.alternatives.get(cid) if transport else None
    compliance = outputs.compliance_results.get(cid)
    raw: dict[str, Any] = candidate.model_dump(mode="json")
    return CandidateComparison(
        arrival_day=raw["arrival_day"]["value"],
        transit_hours=None if estimate is None else estimate.model_dump(mode="json")["total_transit_hours"]["value"],
        cost=raw["cost"]["value"], compliant=None if compliance is None else compliance.compliant, rank=candidate.rank,
        status=estimate.status.value if estimate is not None else ("evaluated" if candidate.evaluable else "not_evaluable"),
        compliance_findings=[] if compliance is None else [
            {"rule_id": rule_id, "passed": result.passed, "reason": result.reason}
            for rule_id, result in sorted(compliance.rule_results.items())
        ])


def compare(runs: Sequence[Run]) -> ComparisonView | ContractError:
    variant_ids = [run.variant_id for run in runs]
    if not 2 <= len(runs) <= 4 or len(set(variant_ids)) != len(variant_ids):
        return ContractError(code="FIELD_INVALID", field="variant_ids", message="compare 2 to 4 distinct variants (FR-WS-07)")
    values = [{f.name: f.value for f in run.effective_input_snapshot.facts} for run in runs]
    names = by_code_point({name for row in values for name in row})
    differences = [InputDifference(input_name=name, values_by_variant={Id(r.variant_id): row.get(name) for r, row in zip(runs, values)})
                   for name in names if len({repr(row.get(name)) for row in values}) > 1]
    candidates = by_code_point({cid for run in runs for cid in run.outputs.analyzer_output.recovery.candidates})
    rows = [CandidateRow(candidate_id=cid, by_variant={
        Id(run.variant_id): _candidate(run, cid) for run in runs if cid in run.outputs.analyzer_output.recovery.candidates})
        for cid in candidates]
    return ComparisonView(
        variant_ids=[Id(v) for v in variant_ids], input_differences=differences, candidates=rows,
        inventory_metrics={Id(run.variant_id): run.outputs.analyzer_output.baseline_impact for run in runs},
        recommendation={Id(run.variant_id): run.outputs.recommended_candidate_id for run in runs},
        dossier_version={Id(run.variant_id): run.dossier_version for run in runs})
