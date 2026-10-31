"""Exact JSON round trip for the interpreter's private scenario state (`_Scenario`), so the orchestrator can store
it and resume clarification (contracts §2; Technical Design §8.2 `scenarios.scenario_json`).

The interpreter keeps its working state as frozen dataclasses (C-10 era) rather
than contract models. This codec tags each value with its kind so decoding
restores the same types: dataclasses, tuples, enums, and the contract models
they contain. Only the classes registered here can be decoded, so stored JSON
never names arbitrary code.
"""

import dataclasses
import json
from enum import Enum
from typing import Any

from app.models.common import ContractModel, ScenarioSubtype, ScenarioType, TypeStatus
from app.models.common import AssumptionKind, Basis, Confirmation, ExtractionMethod
from app.models.provenance import SupportingInput
from app.models.scenario import Conflict, MissingInput, _Fact, _Question, _Scenario, _TypeSuggestion

DATACLASSES: dict[str, type] = {cls.__name__: cls for cls in (_Scenario, _Fact, _Question, _TypeSuggestion)}
MODELS: dict[str, type[ContractModel]] = {cls.__name__: cls for cls in (MissingInput, Conflict, SupportingInput)}
ENUMS: dict[str, type[Enum]] = {cls.__name__: cls for cls in (ScenarioType, ScenarioSubtype, TypeStatus, Basis,
                                                              Confirmation, ExtractionMethod, AssumptionKind)}


class CodecError(ValueError):
    """Stored scenario state names a type this codec does not know."""


def _encode(value: Any) -> Any:
    if isinstance(value, Enum):
        return {"$enum": type(value).__name__, "v": value.value}
    if isinstance(value, ContractModel):
        return {"$model": type(value).__name__, "v": value.model_dump(mode="json")}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {"$dc": type(value).__name__, "v": {f.name: _encode(getattr(value, f.name)) for f in dataclasses.fields(value)}}
    if isinstance(value, tuple):
        return {"$tuple": [_encode(item) for item in value]}
    if isinstance(value, list):
        return [_encode(item) for item in value]
    if isinstance(value, dict):
        return {"$dict": {key: _encode(item) for key, item in value.items()}}
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if not isinstance(value, dict):
        return value
    (tag,) = value.keys() - {"v"} if "v" in value else value.keys()
    if tag == "$tuple":
        return tuple(_decode(item) for item in value["$tuple"])
    if tag == "$dict":
        return {key: _decode(item) for key, item in value["$dict"].items()}
    registry: dict[str, Any] = {"$enum": ENUMS, "$model": MODELS, "$dc": DATACLASSES}.get(tag, {})
    cls = registry.get(value[tag])
    if cls is None:
        raise CodecError(f"unknown stored type {tag} {value.get(tag)!r}")
    if tag == "$enum":
        return cls(value["v"])
    if tag == "$model":
        return cls.model_validate(value["v"])
    return cls(**{name: _decode(item) for name, item in value["v"].items()})


def dumps_scenario(scenario: _Scenario) -> str:
    return json.dumps(_encode(scenario), sort_keys=True, ensure_ascii=False)


def loads_scenario(text: str) -> _Scenario:
    decoded = _decode(json.loads(text))
    if not isinstance(decoded, _Scenario):
        raise CodecError("stored state is not a scenario")
    return decoded
