"""Source propagation for TRACE-computed results (spec §7.1; C-10 resolved 2026-10-31)."""

from collections.abc import Iterator
from typing import Any

import pytest

from app.models.common import Source
from app.models.provenance import propagate_source

S, U = Source.SIMULATED, Source.USER_INPUT


@pytest.mark.parametrize(
    ("inputs", "expected"),
    [
        ([U], U),
        ([U, U, U], U),
        ([S], S),
        ([S, S], S),
        ([U, S], S),
        ([S, U, U, U], S),
        (["user_input", "simulated"], S),
        (["user_input"], U),
    ],
    ids=["one-user", "all-user", "one-simulated", "all-simulated", "mixed", "mostly-user", "strings-mixed", "strings-user"],
)
def test_any_simulated_input_makes_the_result_simulated(inputs: list[Any], expected: Source) -> None:
    assert propagate_source(inputs) is expected


def test_order_and_duplicates_do_not_matter() -> None:
    assert propagate_source([U, S, U]) == propagate_source([S, U]) == propagate_source([S, S, U]) == S


def test_any_iterable_is_accepted() -> None:
    def gen() -> Iterator[Source]:
        yield U
        yield S

    assert propagate_source(gen()) is S
    assert propagate_source((U,)) is U


def test_no_contributing_inputs_fails_closed() -> None:
    # No source is invented for a result without data inputs (D-E2 open until the M8 analyzer paths are inspected).
    with pytest.raises(ValueError, match="none is invented"):
        propagate_source([])


@pytest.mark.parametrize("sap", [Source.SAP_HANA_CLOUD, Source.SAP_GENAI_HUB])
def test_sap_sources_are_not_decided(sap: Source) -> None:
    with pytest.raises(ValueError, match="precedence .* is not decided"):
        propagate_source([U, sap])
    with pytest.raises(ValueError, match="precedence .* is not decided"):
        propagate_source([S, sap])


def test_unknown_source_values_are_rejected() -> None:
    with pytest.raises(ValueError):
        propagate_source(["trace"])


def test_trace_workflow_is_never_a_data_input() -> None:
    with pytest.raises(ValueError, match="never data inputs"):
        propagate_source([U, Source.TRACE_WORKFLOW])
