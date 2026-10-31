"""Canonical JSON for dossier hashing (FR-DOS-07; architecture §7.6, ADR-09A, owner-confirmed).

UTF-8 encoding, recursively sorted object keys, no insignificant whitespace,
floating-point values rejected (never coerced), and list order preserved.
Lists must already be in their documented order; this module never sorts them.

`hash_view` and `compute_dossier_version` (ADR-09B scope) are not here yet:
their input, the contract-facing `Dossier`, waits on C-10, P-40, and P-51.
"""

import json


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
