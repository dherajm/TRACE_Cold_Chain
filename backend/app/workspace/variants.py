"""Workspaces and variants (FR-WS-01, FR-WS-02, FR-WS-06, FR-WS-10; contracts §8.3, §8.4; M8 batch 8C).

The workspace ID is the scenario ID (P-31). The baseline variant is created
with the workspace, has no overrides, and is immutable; it is also the first
decision variant. A variant copies the baseline or another variant's
overrides; a workspace holds at most 10 variants (`VARIANT_LIMIT_EXCEEDED`).
Reset clears a variant's overrides, so its next run equals the baseline's.
IDs come from the injected generator (ADR-25).
"""

from collections.abc import Callable

from app.models.common import ClientScenarioKey, DecisionState, Id, changed
from app.models.errors import ContractError
from app.models.workspace import MAX_VARIANTS, Variant, Workspace

VARIANT_LIMIT_EXCEEDED = "VARIANT_LIMIT_EXCEEDED"
FIELD_INVALID = "FIELD_INVALID"
VARIANT_LOCKED = "VARIANT_LOCKED"
LOCKED_STATES = (DecisionState.APPROVED, DecisionState.EXECUTED_SIMULATED)  # FR-WS-15


def create_workspace(scenario_id: str, ids: Callable[[], str], created_by: str) -> tuple[Workspace, Variant]:
    baseline = Variant(variant_id=Id(ids()), name="Baseline", parent_variant_id=None, input_overrides=[],
                       created_by=Id(created_by), locked=True, is_baseline=True)
    workspace = Workspace(workspace_id=ClientScenarioKey(scenario_id), scenario_id=ClientScenarioKey(scenario_id),
                          baseline_variant_id=baseline.variant_id, variant_ids=[baseline.variant_id],
                          decision_variant_id=baseline.variant_id)
    return workspace, baseline


def create_variant(workspace: Workspace, source: Variant, name: str, ids: Callable[[], str],
                   created_by: str) -> tuple[Workspace, Variant] | ContractError:
    """A copy of `source` (the baseline or another variant of this workspace)."""
    if source.variant_id not in workspace.variant_ids:
        return ContractError(code=FIELD_INVALID, field="source_variant_id", message="not a variant of this workspace")
    if len(workspace.variant_ids) >= MAX_VARIANTS:
        return ContractError(code=VARIANT_LIMIT_EXCEEDED, field="variants",
                             message=f"a scenario has at most {MAX_VARIANTS} variants (FR-WS-02)")
    if not name.strip():
        return ContractError(code=FIELD_INVALID, field="name", message="a variant needs a name")
    variant = Variant(variant_id=Id(ids()), name=name, parent_variant_id=source.variant_id,
                      input_overrides=list(source.input_overrides), created_by=Id(created_by), locked=False,
                      is_baseline=False)
    return changed(workspace, variant_ids=[*workspace.variant_ids, variant.variant_id]), variant


def reset_variant(variant: Variant, decision_variant_id: str, state: DecisionState | None) -> Variant | ContractError:
    """FR-WS-06: the variant's inputs become the baseline's; the caller then runs it again."""
    if variant.is_baseline:
        return ContractError(code=VARIANT_LOCKED, field="variant_id", message="the baseline variant is immutable (P-33)")
    if variant.variant_id == decision_variant_id and state in LOCKED_STATES:
        return ContractError(code=VARIANT_LOCKED, field="variant_id", message="the decision variant is locked after approval")
    return changed(variant, input_overrides=[])


def set_decision_variant(workspace: Workspace, variant_id: str, state: DecisionState | None) -> Workspace | ContractError:
    """FR-WS-10: exactly one decision variant; it cannot change after approval. The caller audits the change."""
    if variant_id not in workspace.variant_ids:
        return ContractError(code=FIELD_INVALID, field="variant_id", message="not a variant of this workspace")
    if state in LOCKED_STATES:
        return ContractError(code=VARIANT_LOCKED, field="variant_id", message="the decision is approved")
    return changed(workspace, decision_variant_id=Id(variant_id))
