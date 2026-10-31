"""TTCE quote rules TQ-01 to TQ-03 (spec §9.6; CLAUDE.md §4.5; EC-TTC-14 to EC-TTC-16).

Validity windows are inclusive at both ends (P-23, owner-approved recommendation).
Day numbers start at 1, so the TQ-02 path is exercised with a window that
starts after analysis Day 1 ("analysis Day 1 is outside its window").
"""

from app.engines.ttce.cost import _CostBreakdown
from app.engines.ttce.estimate import _Estimate
from app.engines.ttce.inputs import UNKNOWN
from app.engines.ttce.quotes import _QuoteUsage
from app.models.common import Basis, EstimateStatus
from tests.unit.engines.ttce.builders import closure, item, leg, only, profile, quote, run

PROFILE = profile(legs=(leg(travel_hours=30, cost_items=(item("freight", 1000),)),))


def usage_of(estimate: _Estimate) -> _QuoteUsage:
    assert estimate.quote_usage is not None
    return estimate.quote_usage


def cost_of(estimate: _Estimate) -> _CostBreakdown:
    assert estimate.cost is not None
    return estimate.cost


def test_tq01_valid_quote_with_transit_replaces_cost_and_transit() -> None:
    estimate = only(profiles=(PROFILE,), quotes=(quote(total_amount=7000, quoted_transit_hours=50),))
    assert (usage_of(estimate).outcome, usage_of(estimate).replaced) == ("used", ("cost", "transit"))
    assert estimate.status == EstimateStatus.ESTIMATED
    assert (estimate.total_transit_hours, estimate.transit_basis, estimate.arrival_day) == (50, Basis.USER_PROVIDED, 4)
    assert estimate.tt_rules_applied is False and estimate.legs == ()
    cost = cost_of(estimate)
    assert (cost.total, cost.total_basis, cost.quote_id, cost.currency) == (7000, Basis.USER_PROVIDED, "Q-1", "EUR")
    assert cost.items == () and "duties and tariffs: not modelled" in cost.excluded_items


def test_ec_ttc_16_quoted_transit_skips_tt_rules_even_with_an_unknown_closure() -> None:
    estimate = only(
        profiles=(PROFILE,),
        quotes=(quote(quoted_transit_hours=50),),
        disruptions=(closure("S-AB", 1, UNKNOWN),),
    )
    assert estimate.status == EstimateStatus.ESTIMATED
    assert estimate.total_transit_hours == 50 and estimate.tt_rules_applied is False
    assert "TT-01 to TT-07 not applied" in usage_of(estimate).note


def test_tcu_usage_is_unknown_when_a_quote_supplies_transit() -> None:
    estimate = only(profiles=(PROFILE,), quotes=(quote(quoted_transit_hours=50),))
    assert estimate.tcu_usage is None
    assert "quote Q-1" in (estimate.tcu_usage_unknown_reason or "")


def test_tq01_quote_without_transit_replaces_cost_only() -> None:
    estimate = only(profiles=(PROFILE,), quotes=(quote(total_amount=7000),))
    assert usage_of(estimate).replaced == ("cost",)
    assert estimate.tt_rules_applied is True
    assert (estimate.total_transit_hours, estimate.transit_basis) == (30, Basis.DERIVED)
    assert cost_of(estimate).total == 7000


def test_quote_basis_is_carried_from_linked_evidence() -> None:
    estimate = only(profiles=(PROFILE,), quotes=(quote(quoted_transit_hours=50, basis=Basis.VERIFIED_EVIDENCE),))
    assert estimate.transit_basis == Basis.VERIFIED_EVIDENCE
    assert cost_of(estimate).total_basis == Basis.VERIFIED_EVIDENCE


def test_ec_ttc_14_quote_outside_its_window_is_not_used_and_flagged() -> None:
    estimate = only(profiles=(PROFILE,), quotes=(quote(validity=(2, 10), quoted_transit_hours=50),))
    usage = usage_of(estimate)
    assert (usage.outcome, usage.replaced) == ("expired_not_used", ())
    assert "TQ-02" in usage.note and "outside its validity window" in usage.note
    assert (estimate.total_transit_hours, estimate.transit_basis, estimate.tt_rules_applied) == (30, Basis.DERIVED, True)
    assert (cost_of(estimate).total, cost_of(estimate).quote_id) == (1000, None)


def test_p23_window_is_inclusive_at_both_ends() -> None:
    estimate = only(profiles=(PROFILE,), quotes=(quote(validity=(1, 1), total_amount=7000),))
    assert usage_of(estimate).outcome == "used"
    assert cost_of(estimate).total == 7000


def test_ec_ttc_15_quote_with_unknown_validity_is_used_and_listed_as_uncertain() -> None:
    estimate = only(profiles=(PROFILE,), quotes=(quote(validity=UNKNOWN, total_amount=7000),))
    usage = usage_of(estimate)
    assert usage.outcome == "used_validity_unknown"
    assert "uncertainty" in usage.note and "TQ-03" in usage.note
    assert cost_of(estimate).total == 7000


def test_quote_applies_only_to_its_own_profile() -> None:
    other = profile("P-2", legs=(leg(travel_hours=40),))
    result = run(profiles=(PROFILE, other), quotes=(quote(quoted_transit_hours=5),))
    estimates = {estimate.profile_id: estimate for estimate in result.alternatives}
    assert estimates["P-1"].total_transit_hours == 5
    assert estimates["P-2"].total_transit_hours == 40 and estimates["P-2"].quote_usage is None
