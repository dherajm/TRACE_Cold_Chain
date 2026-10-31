"""The run record (spec §7.5; contracts §8.3; FR-WS-04, FR-WS-09, FR-WS-14; C-02 / D5; M8).

`make_run` assembles a `Run` from one pipeline execution: the effective-input
snapshot, the outputs and their one trace, the validated dossier, and
`changed_outputs` relative to the variant's previous run. The orchestrator
executes the pipeline and persists the run (M9); a run whose dossier is not
valid is never made (FR-WS-14, `DOSSIER_INVALID`). An analyzer that cannot map
the inputs (`RunInputsInvalid`, `TransportRunError`, a TTCE precondition) is reported by the
orchestrator as `FIELD_INVALID` (422), with the variant unchanged (FR-WS-05).
The sequence increases per variant. Every run carries a dossier (D5).
"""

from app.models.common import Id
from app.models.dossier_document import Dossier
from app.models.errors import ContractError
from app.models.run_outputs import RunOutputs
from app.models.traces import TraceEntry
from app.models.workspace import EffectiveInputs, Run, run_source
from app.workspace.changes import compute_changed_outputs
from app.workspace.edits import run_rejected


def make_run(*, run_id: str, variant_id: str, previous: Run | None, inputs: EffectiveInputs, outputs: RunOutputs,
             trace: list[TraceEntry], dossier: Dossier, dossier_valid: bool, created_by: str,
             created_at: str) -> Run | ContractError:
    if (rejected := run_rejected(dossier_valid)) is not None:
        return rejected
    if previous is not None and previous.variant_id != variant_id:
        raise ValueError("the previous run belongs to another variant")
    changed = compute_changed_outputs(None if previous is None else previous.outputs, outputs,
                                      None if previous is None else previous.dossier_version, dossier.dossier_version)
    return Run(run_id=Id(run_id), variant_id=Id(variant_id), sequence=1 if previous is None else previous.sequence + 1,
               effective_input_snapshot=inputs, versions=outputs.analyzer_output.versions, outputs=outputs, trace=trace,
               dossier=dossier, dossier_version=dossier.dossier_version, changed_outputs=changed,
               created_by=Id(created_by), created_at=created_at, replay_of=None, source=run_source(outputs))
