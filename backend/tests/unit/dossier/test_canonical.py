"""Canonical JSON (FR-DOS-07; architecture §7.6, ADR-09A)."""

from typing import Any

import pytest

from app.dossier.canonical import CanonicalJsonError, canonical_json
from app.models.common import Basis, Source
from app.models.provenance import TracedValue


def test_keys_are_sorted_recursively_without_whitespace() -> None:
    value = {"b": 1, "a": {"z": [3, 1, 2], "y": None}, "c": [{"k": True, "j": "x"}]}
    assert canonical_json(value) == b'{"a":{"y":null,"z":[3,1,2]},"b":1,"c":[{"j":"x","k":true}]}'


def test_list_order_is_preserved() -> None:
    assert canonical_json(["ALT-SUEZ", "ALT-AIR"]) == b'["ALT-SUEZ","ALT-AIR"]'
    assert canonical_json([2, 1]) != canonical_json([1, 2])


def test_insertion_order_does_not_change_the_bytes() -> None:
    first = {"section": 3, "claims": [{"basis": "derived", "value": 420}], "title": "Baseline impact"}
    second = {"title": "Baseline impact", "claims": [{"value": 420, "basis": "derived"}], "section": 3}
    assert canonical_json(first) == canonical_json(second)


def test_output_is_utf8_without_escaping() -> None:
    assert canonical_json({"t": "2–8 °C"}) == '{"t":"2–8 °C"}'.encode("utf-8")


def test_large_integers_stay_exact() -> None:
    assert canonical_json({"amount_minor": 10**30 + 1}) == b'{"amount_minor":1000000000000000000000000000001}'


@pytest.mark.parametrize(
    "value",
    [1.0, 49.95, float("nan"), float("inf"), {"a": [1, {"b": 0.5}]}, [{"x": -2.5}]],
    ids=["one-point-zero", "fraction", "nan", "inf", "nested-dict", "nested-list"],
)
def test_floats_are_rejected_not_coerced(value: Any) -> None:
    with pytest.raises(CanonicalJsonError, match="floating-point"):
        canonical_json(value)


def test_error_names_the_path() -> None:
    with pytest.raises(CanonicalJsonError, match=r"\$\.sections\[1\]\.value"):
        canonical_json({"sections": [{"value": 1}, {"value": 1.5}]})


@pytest.mark.parametrize("value", [{1: "a"}, {"ok": {None: 1}}, {"s": {1, 2}}, {"b": b"x"}, {"o": object()}])
def test_non_json_values_are_rejected(value: Any) -> None:
    with pytest.raises(CanonicalJsonError):
        canonical_json(value)


def test_contract_model_dump_is_canonicalizable() -> None:
    traced = TracedValue[int].model_validate(
        {"value": 420, "null_meaning": None, "unit": "inventory_units", "basis": Basis.SIMULATED,
         "source": Source.SIMULATED, "supporting_inputs": [], "unknown_reason": None}
    )
    out = canonical_json(traced.model_dump(mode="json"))
    assert out.startswith(b'{"basis":"simulated","basis_summary":null,"null_meaning":null,')
    assert canonical_json(traced.model_dump(mode="json")) == out
