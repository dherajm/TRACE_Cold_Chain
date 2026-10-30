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
        "clock_conventions_version": "vk",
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
