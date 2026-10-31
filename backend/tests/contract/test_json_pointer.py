"""Output references and record paths are RFC 6901 JSON Pointers (P-07, owner decision 2026-10-31)."""

from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from app.models.common import JsonPointer, json_pointer, parse_json_pointer

ADAPTER = TypeAdapter(JsonPointer)


@pytest.mark.parametrize(
    ("pointer", "tokens"),
    [
        # RFC 6901 §5 examples (the root "" is deliberately not used).
        ("/foo", ("foo",)),
        ("/foo/0", ("foo", "0")),
        ("/", ("",)),
        ("/a~1b", ("a/b",)),
        ("/c%d", ("c%d",)),
        ("/m~0n", ("m~n",)),
        ("/ ", (" ",)),
        ("/k\"l", ('k"l',)),
        # TRACE shapes: candidate and element IDs as keys, any characters.
        ("/alternatives/ALT-AIR/cost/total", ("alternatives", "ALT-AIR", "cost", "total")),
        ("/alternatives/A.1/arrival_day", ("alternatives", "A.1", "arrival_day")),
        ("/legs/0/travel_hours", ("legs", "0", "travel_hours")),
    ],
)
def test_rfc_6901_pointers_parse_to_their_tokens(pointer: str, tokens: tuple[str, ...]) -> None:
    assert ADAPTER.validate_python(pointer) == pointer
    assert parse_json_pointer(pointer) == tokens
    assert json_pointer(*tokens) == pointer


@pytest.mark.parametrize("tokens", [("A.1",), ("a/b", "c~d"), ("~1",), ("~0/~1",), ("é", ""), ("x", "y", "z")])
def test_escaping_round_trips(tokens: tuple[str, ...]) -> None:
    assert parse_json_pointer(json_pointer(*tokens)) == tokens


def test_escape_order_is_tilde_then_slash() -> None:
    # "~1" must stay a literal "~1", not become "/" (RFC 6901 §4).
    assert json_pointer("~1") == "/~01"
    assert parse_json_pointer("/~01") == ("~1",)


def test_ids_with_dots_stay_unambiguous() -> None:
    # The reason dot paths were rejected: "A.1" is one candidate ID, not two keys.
    assert parse_json_pointer(json_pointer("alternatives", "A.1", "cost")) == ("alternatives", "A.1", "cost")
    assert json_pointer("alternatives", "A.1", "cost") != json_pointer("alternatives", "A", "1", "cost")


@pytest.mark.parametrize("value", ["", "foo", "foo/bar", "alternatives.ALT-AIR.cost", "/a~", "/a~2", "/~x", None, 3])
def test_invalid_pointers_are_rejected(value: Any) -> None:
    with pytest.raises((ValidationError, ValueError)):
        ADAPTER.validate_python(value)


def test_root_pointer_cannot_be_built() -> None:
    with pytest.raises(ValueError, match="at least one token"):
        json_pointer()
