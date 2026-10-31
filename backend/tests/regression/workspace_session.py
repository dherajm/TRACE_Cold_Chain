"""A workspace session over the pure workspace functions, playing the orchestrator's part (M8; M9 persists).

The baseline is the scenario's facts; each accepted edit runs the full pipeline
(`DatasetPipeline`: the analyzer, compliance, the recommendation), builds and
validates the dossier, and makes a run with `changed_outputs` relative to the
variant's previous run. An invalid edit or an invalid dossier leaves the
variant and its current run unchanged (FR-WS-05, FR-WS-14).
"""

from collections.abc import Sequence
from itertools import count
from typing import Any

from app.analyzers.transport_disruption.controls import control_catalog
from app.analyzers.transport_disruption.inputs import RunInputsInvalid
from app.analyzers.transport_disruption.run import TransportRunError
from app.compliance.framework import ComplianceContractViolated
from app.engines.ttce.estimate import TtcePreconditionViolated
from app.analyzers.transport_disruption.schema import INPUT_SCHEMA
from app.models.common import DecisionState
from app.models.errors import ContractError
from app.models.facts import Fact
from app.models.reference import DataRequest
from app.models.routing import EvaluatedControl
from app.models.workspace import EffectiveInputs, InputEdit, Run, Variant, effective_inputs
from app.workspace.edits import resolve_effective_inputs, validate_edits
from app.workspace.runs import make_run
from app.workspace.variants import create_variant, create_workspace, reset_variant
from tests.regression.dataset_pipeline import DatasetPipeline, adapter
from tests.unit.dossier.contract_builders import DossierRun

NOW = "2026-11-01T09:00:00+00:00"
ALL_DATA = [DataRequest(entity_type=t, ids=None) for t in  # type: ignore[arg-type]
            ("carrier", "climate_profile", "node", "route_profile", "segment", "shipment", "tcu")]


def edit(name: str, value: Any, unit: str | None = None, *, assumption: str | None = None) -> InputEdit:
    return InputEdit(input_name=name, value=value, unit=unit, as_assumption=assumption is not None, rationale=assumption,
                     evidence_ids=[])


class Session:
    def __init__(self, facts: Sequence[Fact], scenario_id: str = "SCN-1") -> None:
        self._ids = count(1)
        self.workspace, baseline = create_workspace(scenario_id, self.ids, "user-1")
        self.baseline_inputs = effective_inputs(facts)
        self.variants: dict[str, Variant] = {baseline.variant_id: baseline}
        self.runs: dict[str, list[Run]] = {baseline.variant_id: []}
        self.state: DecisionState | None = DecisionState.COMPLIANCE_CHECKED
        self.pipelines: dict[str, DatasetPipeline] = {}
        first = self._run(baseline.variant_id, self.baseline_inputs)
        assert isinstance(first, Run), first

    def ids(self) -> str:
        return f"ws-{next(self._ids)}"

    @property
    def baseline_id(self) -> str:
        return self.workspace.baseline_variant_id

    def current(self, variant_id: str) -> Run:
        return self.runs[variant_id][-1]

    def controls(self, inputs: EffectiveInputs | None = None) -> list[EvaluatedControl]:
        return control_catalog(inputs or self.baseline_inputs, adapter().load(ALL_DATA))

    def variant(self, name: str, source: str | None = None) -> str:
        made = create_variant(self.workspace, self.variants[source or self.baseline_id], name, self.ids, "user-1")
        if isinstance(made, ContractError):
            raise AssertionError(made)
        self.workspace, variant = made
        self.variants[variant.variant_id] = variant
        self.runs[variant.variant_id] = []
        first = self._run(variant.variant_id, self.inputs_of(variant))
        assert isinstance(first, Run), first
        return variant.variant_id

    def inputs_of(self, variant: Variant) -> EffectiveInputs:
        return resolve_effective_inputs(self.baseline_inputs.facts, variant.input_overrides,
                                        self.baseline_inputs.unknown_inputs, input_schema=INPUT_SCHEMA, ids=self.ids,
                                        now=NOW)

    def edit(self, variant_id: str, *edits: InputEdit, dossier_valid: bool | None = None) -> Run | list[ContractError]:
        variant = self.variants[variant_id]
        result = validate_edits(variant, edits, controls=self.controls(), data=adapter().load(ALL_DATA),
                                input_schema=INPUT_SCHEMA, decision_variant_id=self.workspace.decision_variant_id,
                                decision_state=self.state, baseline=self.baseline_inputs, ids=self.ids, actor="user-1",
                                now=NOW)
        if isinstance(result, list):
            return result
        updated, inputs = result
        run = self._run(variant_id, inputs, dossier_valid)
        if isinstance(run, Run):
            self.variants[variant_id] = updated  # committed only with its run (FR-WS-14 rollback otherwise)
            return run
        return [run]

    def reset(self, variant_id: str) -> Run | ContractError:
        reset = reset_variant(self.variants[variant_id], self.workspace.decision_variant_id, self.state)
        if isinstance(reset, ContractError):
            return reset
        run = self._run(variant_id, self.inputs_of(reset))
        if isinstance(run, Run):
            self.variants[variant_id] = reset
        return run

    def _run(self, variant_id: str, inputs: EffectiveInputs, dossier_valid: bool | None = None) -> Run | ContractError:
        try:
            pipeline = DatasetPipeline(inputs.facts, inputs.unknown_inputs)
        except (RunInputsInvalid, TransportRunError, TtcePreconditionViolated, ComplianceContractViolated) as exc:  # the orchestrator reports these as 422 (FR-WS-05)
            return ContractError(code="FIELD_INVALID", field=None, message=str(exc))
        run_id = self.ids()
        dossier = DossierRun(pipeline, facts=inputs.facts, run_id=run_id, variant_id=variant_id)
        valid = dossier.validate().valid if dossier_valid is None else dossier_valid
        previous = self.runs[variant_id][-1] if self.runs[variant_id] else None
        run = make_run(run_id=run_id, variant_id=variant_id, previous=previous, inputs=inputs, outputs=pipeline.outputs,
                       trace=list(pipeline.trace.entries), dossier=dossier.dossier, dossier_valid=valid,
                       created_by="user-1", created_at=NOW)
        if isinstance(run, Run):
            self.runs[variant_id].append(run)
            self.pipelines[run_id] = pipeline
        return run
