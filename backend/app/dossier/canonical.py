"""Canonical JSON for dossier hashing (FR-DOS-07; architecture §7.6, ADR-09A, owner-confirmed).

UTF-8 encoding, recursively sorted object keys, no insignificant whitespace,
floating-point values rejected (never coerced), and list order preserved.
Lists must already be in their documented order; this module never sorts them.

`hash_view` is the only place that defines the hash scope (ADR-09B, C-01,
owner-confirmed): sections 1 to 9 and the model and dataset versions. It
excludes the run and variant IDs, the generation time, section 10 (audit
history, rendered live), any LLM narrative, and the `dossier_version` inside
section 9, since a hash cannot contain itself.
"""

import hashlib
import json
from typing import Any


class CanonicalJsonError(ValueError):
    """The value cannot be represented canonically. A contract violation: callers pass JSON-native data."""


def _check(value: object, path: str) -> None:
    if isinstance(value, float):
        raise CanonicalJsonError(f"floating-point value at {path}; use integer units")
    if value is None or isinstance(value, (str, int)):  # bool is an int subclass and is valid JSON
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check(item, f"{path}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalJsonError(f"non-string object key {key!r} at {path}")
            _check(item, f"{path}.{key}")
        return
    raise CanonicalJsonError(f"unsupported type {type(value).__name__} at {path}")


def canonical_json(value: object) -> bytes:
    """Serialize JSON-native data (e.g. `model_dump(mode="json")` output) to canonical UTF-8 bytes."""
    _check(value, "$")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


HASHED_SECTIONS = range(1, 10)


def hash_view(dossier: Any) -> dict[str, Any]:
    """The hashed projection of a `Dossier` (or its JSON form)."""
    data = dossier if isinstance(dossier, dict) else dossier.model_dump(mode="json")
    sections = []
    for section in data["sections"]:
        if section["number"] not in HASHED_SECTIONS:
            continue
        if section["number"] == 9:
            section = {**section, "content": {k: v for k, v in section["content"].items() if k != "dossier_version"}}
        sections.append(section)
    return {"sections": sections, "versions": data["versions"]}


def compute_dossier_version(dossier: Any) -> str:
    """FR-DOS-07: SHA-256 (hex) of the canonical JSON of the hash view."""
    return hashlib.sha256(canonical_json(hash_view(dossier))).hexdigest()
