"""TTCE cost rules TC-01 to TC-05 (spec §9.3; CLAUDE.md §4.5; FR-TTC-02; EC-TTC)."""

from typing import Any

import pytest

from app.engines.ttce.cost import _CostBreakdown, _CostLine
from app.engines.ttce.estimate import _Estimate
from app.engines.ttce.inputs import UNKNOWN, _CapacityThreshold, _Element, _Leg, _PackagingProfile, _Shipment
from app.engines.ttce.rules import EXCLUDED_COST_ITEMS, round_half_up_bp
from app.models.common import Basis, ChargeBasis, EstimateStatus
from tests.unit.engines.ttce.builders import closure, item, leg, only, profile, restriction


def single(*legs: _Leg, profile_fields: dict[str, Any] | None = None, **fields: Any) -> _Estimate:
    return only(profiles=(profile(legs=legs, **(profile_fields or {})),), **fields)


def cost_of(estimate: _Estimate) -> _CostBreakdown:
    assert estimate.cost is not None
    return estimate.cost


def line(estimate: _Estimate, code: str) -> _CostLine:
    return next(line for line in cost_of(estimate).items if line.code == code)


# --- TC-01, TC-02 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("charge_basis", "quantity", "amount"),
    [
        (ChargeBasis.PER_KG, 500, 5000),  # 10 pallets × 50 kg
        (ChargeBasis.PER_PALLET, 10, 100),
        (ChargeBasis.PER_CONTAINER, 1, 10),
        (ChargeBasis.PER_SHIPMENT, 1, 10),
    ],
)
def test_tc01_tc02_charge_quantities_and_line_amounts(charge_basis: ChargeBasis, quantity: int, amount: int) -> None:
    estimate = single(leg(cost_items=(item("x", 10, charge_basis=charge_basis),)))
    assert (line(estimate, "x").charge_quantity, line(estimate, "x").amount) == (quantity, amount)
    assert cost_of(estimate).total == amount


@pytest.mark.parametrize(("units", "pallets", "containers"), [(1000, 10, 1), (1001, 11, 2), (99, 1, 1), (0, 0, 0)])
def test_tc01_rounds_pallets_and_containers_up(units: int, pallets: int, containers: int) -> None:
    estimate = single(leg(), shipment=_Shipment(units, _PackagingProfile(100, 50, 10)))
    quantities = cost_of(estimate).charge_quantities
    assert quantities is not None
    assert (quantities.pallets, quantities.gross_kg, quantities.containers, quantities.shipments) == (
        pallets, pallets * 50, containers, 1,
    )


@pytest.mark.parametrize(("base", "bp", "expected"), [(333, 1500, 50), (330, 1500, 50), (329, 1500, 49), (0, 1500, 0), (1_000_000, 1500, 150_000)])
def test_ec_ttc_07_round_half_up(base: int, bp: int, expected: int) -> None:
    assert round_half_up_bp(base, bp) == expected


def test_ec_ttc_07_percentage_item_rounds_half_up() -> None:
    estimate = single(
        leg(cost_items=(item("freight", 333), item("fuel", 1500, charge_basis=ChargeBasis.PCT_OF, pct_of_codes=("freight",)))),
    )
    assert line(estimate, "fuel").amount == 50
    assert cost_of(estimate).total == 383


def test_percentage_of_several_items_across_legs() -> None:
    estimate = single(
        leg("A", "B", cost_items=(item("a", 1000),)),
        leg("B", "C", cost_items=(item("b", 3000), item("pct", 1000, charge_basis=ChargeBasis.PCT_OF, pct_of_codes=("a", "b")))),
    )
    assert line(estimate, "pct").amount == 400


def test_percentage_ignores_a_referenced_item_that_does_not_apply() -> None:
    estimate = single(
        leg(cost_items=(
            item("a", 1000),
            item("b", 3000, condition="when_disruption_active:S-AB"),
            item("pct", 1000, charge_basis=ChargeBasis.PCT_OF, pct_of_codes=("a", "b")),
        )),
    )
    assert line(estimate, "b").applied is False
    assert line(estimate, "pct").amount == 100


# --- TC-03 conditional items --------------------------------------------------------


def test_tc03_conditional_item_applies_when_closure_active_at_leg_start() -> None:
    estimate = single(
        leg(cost_items=(item("surcharge", 500, condition="when_disruption_active:S-AB"),)),
        disruptions=(closure("S-AB", 1, 2),),
    )
    assert (line(estimate, "surcharge").applied, line(estimate, "surcharge").amount) == (True, 500)


def test_tc03_conditional_item_not_applied_without_active_disruption() -> None:
    estimate = single(leg(cost_items=(item("surcharge", 500, condition="when_disruption_active:S-AB"),)))
    surcharge = line(estimate, "surcharge")
    assert (surcharge.applied, surcharge.amount) == (False, None)
    assert (surcharge.not_applied_reason or "").startswith("not applied:")
    assert cost_of(estimate).total == 0


def test_tc03_checks_the_start_of_the_items_own_leg() -> None:
    # Leg 2 starts at hour 30, after the closure on S-BC (Day 1 only) has ended.
    estimate = single(
        leg("A", "B", travel_hours=30),
        leg("B", "C", cost_items=(item("surcharge", 500, condition="when_disruption_active:S-BC"),)),
        disruptions=(closure("S-BC", 1, 1),),
    )
    assert line(estimate, "surcharge").applied is False


def test_tc03_capacity_restriction_also_triggers_the_item() -> None:
    estimate = single(
        leg(cost_items=(item("surcharge", 500, condition="when_disruption_active:B"),)),
        elements=(_Element("B", capacity_delay_table=(_CapacityThreshold(0, 0),)),),
        disruptions=(restriction("B", 1, 2, 50),),
    )
    assert line(estimate, "surcharge").applied is True


def test_ec_ttc_21_surcharge_applies_with_started_closure_of_unknown_duration() -> None:
    estimate = single(
        leg(cost_items=(item("freight", 1000), item("surcharge", 500, condition="when_disruption_active:S-AB"))),
        disruptions=(closure("S-AB", 1, UNKNOWN),),
    )
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert line(estimate, "surcharge").applied is True
    assert cost_of(estimate).total == 1500


def test_conditional_item_on_a_leg_never_reached_is_unknown() -> None:
    estimate = single(
        leg("A", "B", travel_hours=None),
        leg("B", "C", cost_items=(item("surcharge", 500, condition="when_disruption_active:S-BC"),)),
    )
    surcharge = line(estimate, "surcharge")
    assert (surcharge.applied, surcharge.amount) == (None, None)
    assert cost_of(estimate).total is None


def test_capacity_restriction_of_unknown_duration_leaves_the_condition_unknown() -> None:
    estimate = single(
        leg(cost_items=(item("surcharge", 500, condition="when_disruption_active:B"),)),
        elements=(_Element("B", capacity_delay_table=(_CapacityThreshold(0, 0),)),),
        disruptions=(restriction("B", 1, UNKNOWN, 50),),
    )
    assert line(estimate, "surcharge").applied is None
    assert cost_of(estimate).total is None


# --- TC-04 change fee ---------------------------------------------------------------


def test_tc04_change_fee_not_applied_to_the_current_plan() -> None:
    estimate = single(leg(), profile_fields={"change_fee": 200}, current_plan_profile_id="P-1")
    fee = line(estimate, "change_fee")
    assert (fee.applied, fee.amount, fee.not_applied_reason) == (False, None, "not applied: current plan")
    assert estimate.is_current_plan is True
    assert cost_of(estimate).total == 0


def test_tc04_change_fee_applied_to_other_alternatives() -> None:
    estimate = single(leg(), profile_fields={"change_fee": 200})
    assert (line(estimate, "change_fee").applied, cost_of(estimate).total) == (True, 200)


def test_unknown_change_fee_matters_only_when_applied() -> None:
    current = single(leg(), profile_fields={"change_fee": UNKNOWN}, current_plan_profile_id="P-1")
    other = single(leg(), profile_fields={"change_fee": UNKNOWN})
    assert cost_of(current).total == 0
    assert cost_of(other).total is None and other.status == EstimateStatus.COST_UNKNOWN


# --- TC-05 totals ----------------------------------------------------------------------


def test_ec_ttc_06_unknown_rate_makes_total_unknown_but_lists_known_items() -> None:
    estimate = single(leg(cost_items=(item("known", 700), item("missing", UNKNOWN))))
    assert estimate.status == EstimateStatus.COST_UNKNOWN
    assert line(estimate, "known").amount == 700
    assert line(estimate, "missing").amount is None
    assert cost_of(estimate).total is None and cost_of(estimate).total_basis == Basis.UNKNOWN
    assert "missing" in (cost_of(estimate).unknown_reason or "")
    assert estimate.total_transit_hours == 10  # transit is unaffected


def test_unknown_rate_on_an_item_that_does_not_apply_is_harmless() -> None:
    estimate = single(leg(cost_items=(item("x", 700), item("y", UNKNOWN, condition="when_disruption_active:S-AB"))))
    assert cost_of(estimate).total == 700


def test_ec_ttc_08_mixed_currencies_make_total_unknown() -> None:
    estimate = single(leg(cost_items=(item("eur", 100), item("usd", 100, currency="USD"))))
    assert estimate.status == EstimateStatus.COST_UNKNOWN
    assert cost_of(estimate).currency is None
    assert "mixed currencies" in (cost_of(estimate).unknown_reason or "")
    assert [line.amount for line in cost_of(estimate).items[:2]] == [100, 100]


def test_items_in_a_currency_other_than_the_alternatives_make_total_unknown() -> None:
    # The change fee is not applied, so every applicable item is USD, but the alternative is in EUR.
    estimate = single(leg(cost_items=(item("usd", 100, currency="USD"),)), current_plan_profile_id="P-1")
    assert estimate.status == EstimateStatus.COST_UNKNOWN
    assert cost_of(estimate).currency is None
    assert "mixed currencies: EUR, USD" in (cost_of(estimate).unknown_reason or "")


@pytest.mark.parametrize(
    "shipment",
    [None, _Shipment(UNKNOWN, _PackagingProfile(100, 50, 10)), _Shipment(1000, UNKNOWN)],
)
def test_ec_ttc_19_unknown_quantity_makes_cost_unknown_but_transit_known(shipment: _Shipment | None) -> None:
    estimate = single(
        leg(cost_items=(item("per_kg", 2, charge_basis=ChargeBasis.PER_KG), item("flat", 300))), shipment=shipment
    )
    assert estimate.status == EstimateStatus.COST_UNKNOWN
    assert estimate.total_transit_hours == 10 and estimate.arrival_day == 2
    assert line(estimate, "flat").amount == 300
    assert line(estimate, "per_kg").amount is None
    assert cost_of(estimate).charge_quantities is None and cost_of(estimate).total is None


def test_total_is_derived_and_lists_excluded_items() -> None:
    estimate = single(leg(cost_items=(item("x", 100),)))
    cost = cost_of(estimate)
    assert (cost.total, cost.total_basis, cost.currency) == (100, Basis.DERIVED, "EUR")
    assert cost.excluded_items == EXCLUDED_COST_ITEMS
    assert "duties and tariffs: not modelled" in cost.excluded_items
    assert line(estimate, "x").rate_basis == Basis.SIMULATED
