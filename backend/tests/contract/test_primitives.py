"""Units and primitive types enforce their documented constraints (AGENT_CONTRACTS.md §1.2)."""

from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from app.models.common import (
    BasisPoints,
    CapacityPct,
    ClientScenarioKey,
    CurrencyCode,
    Day,
    Hours,
    Id,
    InventoryUnits,
    Kg,
    Money,
    TemperatureC,
    UtcTimestamp,
)

NOT_INTEGERS = [1.0, 2.5, "3", True, None]


def _valid(tp: Any, value: Any) -> Any:
    return TypeAdapter(tp).validate_python(value)


def _invalid(tp: Any, value: Any) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(tp).validate_python(value)


@pytest.mark.parametrize(
    ("tp", "minimum"),
    [(Day, 1), (Hours, 0), (InventoryUnits, 0), (Kg, 0), (BasisPoints, 0), (CapacityPct, 0)],
    ids=["Day", "Hours", "InventoryUnits", "Kg", "BasisPoints", "CapacityPct"],
)
def test_bounded_integer_types_enforce_minimum(tp: Any, minimum: int) -> None:
    assert _valid(tp, minimum) == minimum
    _invalid(tp, minimum - 1)


@pytest.mark.parametrize(
    "tp",
    [Day, Hours, InventoryUnits, Kg, TemperatureC, BasisPoints, CapacityPct],
    ids=["Day", "Hours", "InventoryUnits", "Kg", "TemperatureC", "BasisPoints", "CapacityPct"],
)
@pytest.mark.parametrize("value", NOT_INTEGERS, ids=repr)
def test_integer_types_reject_non_integers(tp: Any, value: Any) -> None:
    _invalid(tp, value)


def test_temperature_allows_negative_and_zero() -> None:
    assert _valid(TemperatureC, -20) == -20
    assert _valid(TemperatureC, 0) == 0


def test_capacity_pct_upper_bound_is_100() -> None:
    # Technical Design default for P-03 (0–100 inclusive).
    assert _valid(CapacityPct, 100) == 100
    _invalid(CapacityPct, 101)


@pytest.mark.parametrize("code", ["EUR", "USD"])
def test_currency_code_accepts_three_uppercase_letters(code: str) -> None:
    assert _valid(CurrencyCode, code) == code


@pytest.mark.parametrize("code", ["eur", "EU", "EURO", "E1R", ""])
def test_currency_code_rejects_other_strings(code: str) -> None:
    # Technical Design default for P-04 (pattern, not the full ISO 4217 list).
    _invalid(CurrencyCode, code)


def test_money_holds_integer_minor_units() -> None:
    money = Money(amount_minor=1_367_500, currency="EUR")
    assert money.model_dump(mode="json") == {"amount_minor": 1367500, "currency": "EUR"}


@pytest.mark.parametrize("amount", [13675.0, "1367500", True])
def test_money_rejects_non_integer_amounts(amount: Any) -> None:
    with pytest.raises(ValidationError):
        Money(amount_minor=amount, currency="EUR")


def test_money_requires_both_fields() -> None:
    with pytest.raises(ValidationError):
        Money.model_validate({"amount_minor": 1})
    with pytest.raises(ValidationError):
        Money.model_validate({"currency": "EUR"})


@pytest.mark.parametrize(
    "stamp",
    ["2026-10-30T12:00:00Z", "2026-10-30T12:00:00+00:00", "2026-10-30T12:00:00.123456Z"],
)
def test_utc_timestamp_accepts_iso_8601_utc(stamp: str) -> None:
    assert _valid(UtcTimestamp, stamp) == stamp


@pytest.mark.parametrize(
    "stamp",
    ["2026-10-30T12:00:00", "2026-10-30T12:00:00+05:30", "2026-10-30", "30/10/2026 12:00", "", "now"],
)
def test_utc_timestamp_rejects_non_utc_or_non_iso(stamp: str) -> None:
    _invalid(UtcTimestamp, stamp)


def test_client_scenario_key_is_distinct_from_id() -> None:
    # Id is server-generated; ClientScenarioKey is client-supplied (contracts §1.2).
    assert ClientScenarioKey is not Id
    assert ClientScenarioKey.__name__ == "ClientScenarioKey"
    assert Id.__name__ == "Id"


@pytest.mark.parametrize("tp", [Id, ClientScenarioKey], ids=["Id", "ClientScenarioKey"])
def test_identifier_types_are_strings(tp: Any) -> None:
    assert _valid(tp, "abc") == "abc"
    _invalid(tp, 123)
