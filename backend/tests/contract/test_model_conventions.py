"""Every contract model follows Technical Design §5.1: extra="forbid", frozen, no floats."""

import importlib
import inspect
import pkgutil
import types
import typing
from typing import Any

import pytest
from pydantic import BaseModel

import app.models
from app.models.common import ContractModel


def _contract_models() -> list[type[BaseModel]]:
    found: dict[str, type[BaseModel]] = {}
    for info in pkgutil.iter_modules(app.models.__path__, "app.models."):
        module = importlib.import_module(info.name)
        for obj in vars(module).values():
            if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == module.__name__:
                found[f"{obj.__module__}.{obj.__qualname__}"] = obj
    return [found[name] for name in sorted(found)]


MODELS = _contract_models()


def _contains_float(annotation: Any) -> bool:
    # Type aliases such as pydantic's JsonValue are not expanded here; the
    # float-free JSON value is checked at runtime (test_provenance.py).
    if annotation is float:
        return True
    return any(_contains_float(arg) for arg in typing.get_args(annotation))


def test_models_were_discovered() -> None:
    names = {model.__name__ for model in MODELS}
    assert {"ContractModel", "Money", "InputRef", "SupportingInput", "TracedValue", "InputValue",
            "RulePackVersion", "VersionSet", "ContractError"} <= names


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_model_derives_from_contract_model(model: type[BaseModel]) -> None:
    assert issubclass(model, ContractModel)


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_model_forbids_extra_and_is_frozen(model: type[BaseModel]) -> None:
    assert model.model_config.get("extra") == "forbid"
    assert model.model_config.get("frozen") is True


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_model_has_no_float_fields(model: type[BaseModel]) -> None:
    for name, field in model.model_fields.items():
        assert not _contains_float(field.annotation), f"{model.__name__}.{name} allows float"
        for meta in field.metadata:
            assert meta is not float


def test_float_detector_finds_nested_float() -> None:
    assert _contains_float(list[int | float])
    assert _contains_float(dict[str, typing.Optional[float]])
    assert not _contains_float(types.NoneType | int)
