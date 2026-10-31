"""D-E2 finding (M2-M5 only): every inspected unknown result is reached only after reading at least one data input.

Each case drives one unknown-producing branch and checks that the result is
unknown (or, for compliance, an `insufficient_data` fail) and that its reason
names the data element that was read. A reason naming a read input shows the
result's supporting inputs cannot be empty. The Stock-out Clock has no unknown
outputs: an unknown arrival day is refused (tests/unit/engines/stockout).
"""

from typing import Any

import pytest

from app.engines.ttce.inputs import NOT_ESTIMABLE, _CapacityThreshold, _Element, _Shipment, _WeatherDelay
from app.models.common import ChargeBasis, EstimateStatus, LegMode
from tests.unit.compliance import builders as gdp
from tests.unit.engines.ttce import builders as ttce
from tests.unit.recovery import builders as rec

TABLE = (_CapacityThreshold(min_pct=40, added_hours=12),)
WEATHER = (_WeatherDelay(LegMode.ROAD, "severe_storm", 6),)


def segment(**fields: Any) -> _Element:
    return _Element("S-AB", **fields)


# --- TTCE: transit unknown (timeline.py) ---------------------------------------------

TRANSIT_CASES = {
    "TT-01 closure of unknown duration": (
        {"disruptions": (ttce.closure("S-AB", 1, "unknown", "CL-9"),)}, ["CL-9", "S-AB"]),
    "TT-02 restriction of unknown duration": (
        {"elements": (segment(capacity_delay_table=TABLE),), "disruptions": (ttce.restriction("S-AB", 1, "unknown", 50, "CAP-9"),)},
        ["CAP-9", "S-AB"]),
    "TT-02 two active restrictions": (
        {"elements": (segment(capacity_delay_table=TABLE),),
         "disruptions": (ttce.restriction("S-AB", 1, 5, 50, "CAP-1"), ttce.restriction("S-AB", 1, 5, 60, "CAP-2"))},
        ["S-AB", "2 capacity restrictions"]),
    "TT-02 not estimable": (
        {"elements": (segment(capacity_delay_table=(_CapacityThreshold(40, NOT_ESTIMABLE),)),),
         "disruptions": (ttce.restriction("S-AB", 1, 5, 50),)},
        ["S-AB", "50 %"]),
    "TT-02 no threshold covers": (
        {"elements": (segment(capacity_delay_table=(_CapacityThreshold(60, 12),)),), "disruptions": (ttce.restriction("S-AB", 1, 5, 50),)},
        ["S-AB", "50 %"]),
    "TT-03 two weather conditions": (
        {"elements": (_Element("A", weather_delay_table=WEATHER), segment(weather_delay_table=WEATHER)),
         "weather_conditions": (ttce.weather("A", 1, 5), ttce.weather("S-AB", 1, 5))},
        ["A", "S-AB"]),
    "TT-00 missing travel time": (
        {"profiles": (ttce.profile(legs=(ttce.leg(travel_hours=None),)),)}, ["leg 1", "A to B"]),
}


@pytest.mark.parametrize("case", list(TRANSIT_CASES))
def test_transit_unknown_reason_names_the_inputs_read(case: str) -> None:
    fields, named = TRANSIT_CASES[case]
    estimate = ttce.only(**fields)
    assert estimate.status == EstimateStatus.TRANSIT_UNKNOWN
    assert estimate.arrival_day is None
    for name in named:
        assert name in (estimate.status_reason or ""), (case, name, estimate.status_reason)


def test_tcu_usage_unknown_names_the_transit_inputs_or_the_quote() -> None:
    via_transit = ttce.only(disruptions=(ttce.closure("S-AB", 1, "unknown", "CL-9"),))
    assert via_transit.tcu_usage is None and "CL-9" in (via_transit.tcu_usage_unknown_reason or "")
    via_quote = ttce.only(quotes=(ttce.quote(quoted_transit_hours=40),))
    assert via_quote.tcu_usage is None and "Q-1" in (via_quote.tcu_usage_unknown_reason or "")


# --- TTCE: cost unknown (cost.py) ------------------------------------------------------


def cost_of(**fields: Any) -> Any:
    estimate = ttce.only(**fields)
    assert estimate.cost is not None
    return estimate.cost


def with_items(*items: Any, **profile_fields: Any) -> dict[str, Any]:
    return {"profiles": (ttce.profile(legs=(ttce.leg(cost_items=items),), **profile_fields),)}


COST_CASES = {
    "rate unknown": (with_items(ttce.item("FRT", "unknown")), ["FRT", "rate unknown"]),
    "change fee unknown": (with_items(ttce.item("FRT", 100), change_fee="unknown"), ["change_fee"]),
    "shipment absent": (
        {**with_items(ttce.item("FRT", 100, charge_basis=ChargeBasis.PER_PALLET)), "shipment": None},
        ["FRT", "shipment quantity or packaging unknown"]),
    "shipment quantity unknown": (
        {**with_items(ttce.item("FRT", 100, charge_basis=ChargeBasis.PER_PALLET)),
         "shipment": _Shipment(quantity="unknown", packaging_profile=ttce.PACKAGING)},
        ["FRT", "shipment quantity or packaging unknown"]),
    "condition not evaluable": (
        {**with_items(ttce.item("SUR", 100, condition="when_disruption_active:S-AB")),
         "elements": (segment(capacity_delay_table=TABLE),), "disruptions": (ttce.restriction("S-AB", 1, "unknown", 50),)},
        ["SUR", "S-AB"]),
    "referenced item unknown": (
        with_items(ttce.item("FRT", "unknown"), ttce.item("FUEL", 1500, charge_basis=ChargeBasis.PCT_OF, pct_of_codes=("FRT",))),
        ["FUEL", "FRT"]),
    "mixed currencies": (with_items(ttce.item("FRT", 100, currency="USD")), ["mixed currencies", "USD"]),
}


@pytest.mark.parametrize("case", list(COST_CASES))
def test_cost_unknown_reason_names_the_inputs_read(case: str) -> None:
    fields, named = COST_CASES[case]
    cost = cost_of(**fields)
    assert cost.total is None and cost.unknown_reason
    for name in named:
        assert name in cost.unknown_reason, (case, name, cost.unknown_reason)


# --- Recovery Planner: not evaluable (candidates.py) ---------------------------------


def test_transit_unknown_candidate_reason_carries_the_estimate_reason() -> None:
    estimate = rec.estimate("ALT-X", None, status=EstimateStatus.TRANSIT_UNKNOWN)
    candidate = rec.by_id(rec.plan(estimates=(estimate,)))["ALT-X"]
    assert candidate.rank is None and candidate.evaluation.evaluable is False
    assert (candidate.evaluation.not_ranked_reason or "").startswith("transit_unknown: ")


def test_supply_option_with_unknown_current_plan_arrival_names_why() -> None:
    result = rec.plan(options=(rec.option("OPT-X", 400, 5),), baseline_arrival_day=None)
    candidate = rec.by_id(result)["OPT-X"]
    assert candidate.rank is None
    assert "closure of unknown duration" in (candidate.evaluation.not_ranked_reason or "")


# --- Compliance: insufficient_data is a fail that names the data checked -------------


@pytest.mark.parametrize(
    ("fields", "rule", "named"),
    [
        ({"legs": ()}, "GDP-TEMP-01", "no legs"),
        ({"tcu_usage": None}, "GDP-TRANSIT-01", "TCU usage hours are unknown"),
        ({"shipment_released": None}, "GDP-STATUS-01", "release status unknown"),
    ],
)
def test_insufficient_data_fails_and_names_the_missing_data(fields: dict[str, Any], rule: str, named: str) -> None:
    (result,) = gdp.evaluate(gdp.subject(**fields))
    rule_result = gdp.results_of(result)[rule]
    assert rule_result.passed is False
    assert rule_result.reason.startswith("insufficient_data") and named in rule_result.reason
