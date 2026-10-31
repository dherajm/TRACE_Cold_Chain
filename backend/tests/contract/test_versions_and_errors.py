"""VersionSet (AGENT_CONTRACTS.md §1.4) and ContractError (§1.5).

Version string values are P-08 and C-09; these tests use neutral strings and
do not fix any value.
"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.models.errors import ContractError
from app.models.versions import RulePackVersion, VersionSet


def version_set(**overrides: Any) -> dict[str, Any]:
    return {
        "analyzer_id": "analyzer-a",
        "analyzer_version": "va",
        "ttce_time_version": "vt",
        "ttce_cost_version": "vc",
        "ttce_quote_version": "vq",
        "clock_conventions_version": "vk",
        "recovery_planner_version": "vr",
        "compliance_engine_version": "ve",
        "interpreter_derivation_version": "vi",
        "rule_packs": [{"rule_pack_id": "pack-a", "rule_pack_version": "vp", "rule_set_version": "vs"}],
        "dataset_version": "vd",
        **overrides,
    }


@pytest.mark.parametrize("field", list(version_set()))
def test_version_set_fields_are_required(field: str) -> None:
    data = version_set()
    del data[field]
    with pytest.raises(ValidationError):
        VersionSet.model_validate(data)


@pytest.mark.parametrize("field", ["rule_pack_id", "rule_pack_version", "rule_set_version"])
def test_rule_pack_version_fields_are_required(field: str) -> None:
    data = version_set()["rule_packs"][0]
    del data[field]
    with pytest.raises(ValidationError):
        RulePackVersion.model_validate(data)


def test_version_set_round_trips_through_json() -> None:
    vs = VersionSet.model_validate(version_set())
    dumped = vs.model_dump(mode="json")
    assert dumped == version_set()
    assert VersionSet.model_validate(dumped) == vs


def test_version_set_rejects_extra_fields_and_mutation() -> None:
    with pytest.raises(ValidationError):
        VersionSet.model_validate(version_set(llm_version="x"))
    vs = VersionSet.model_validate(version_set())
    with pytest.raises(ValidationError):
        vs.analyzer_id = "other"


def test_contract_error_field_is_required_but_nullable() -> None:
    err = ContractError(code="SCENARIO_INPUT_EMPTY", field=None, message="description or structured facts required")
    assert err.model_dump(mode="json") == {
        "code": "SCENARIO_INPUT_EMPTY",
        "field": None,
        "message": "description or structured facts required",
    }
    with pytest.raises(ValidationError):
        ContractError.model_validate({"code": "FIELD_INVALID", "message": "bad"})


def test_contract_error_rejects_extra_fields_and_mutation() -> None:
    with pytest.raises(ValidationError):
        ContractError.model_validate({"code": "X", "field": None, "message": "m", "stack": "trace"})
    err = ContractError(code="FIELD_INVALID", field="safety_stock", message="must be a non-negative integer")
    with pytest.raises(ValidationError):
        err.code = "OTHER"


def test_recovery_planner_version_is_a_required_field() -> None:
    # Owner decision C-11 (2026-10-31): required, like every other model version.
    assert VersionSet.model_fields["recovery_planner_version"].is_required()
    data = version_set()
    del data["recovery_planner_version"]
    with pytest.raises(ValidationError):
        VersionSet.model_validate(data)


@pytest.mark.parametrize("field", ["ttce_quote_version", "compliance_engine_version"])
def test_v1a_and_g1v_versions_are_required_fields(field: str) -> None:
    # Owner decisions V-1a and G-1v (2026-10-31): TQ rules and CMP-AGG-01 carry their own versions.
    assert VersionSet.model_fields[field].is_required()


def test_approved_component_versions_validate_in_a_version_set() -> None:
    from app.engines.stockout.rules import CLOCK_CONVENTIONS_VERSION
    from app.recovery.rules import RECOVERY_PLANNER_VERSION

    vs = VersionSet.model_validate(
        version_set(clock_conventions_version=CLOCK_CONVENTIONS_VERSION, recovery_planner_version=RECOVERY_PLANNER_VERSION)
    )
    assert (vs.clock_conventions_version, vs.recovery_planner_version) == ("clock-v1", "recovery-planner-v1")
