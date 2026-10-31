"""TTCE cost rules TC-01 to TC-05 (`ttce-cost-v1`; spec §9.3; CLAUDE.md §4.5).

Pure, integer minor units. Known items are always listed, even when the
total is unknown (TC-05). Currencies are never converted.

A conditional item whose condition cannot be evaluated is unknown, not
guessed: its leg was never reached because transit became unknown, or a
capacity restriction of unknown duration has started on its element.
A `pct_of` item takes the sum of the referenced items that apply.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.engines.ttce.inputs import (
    ALWAYS,
    UNKNOWN,
    WHEN_DISRUPTION_ACTIVE,
    Unknown,
    _CostItem,
    _Disruption,
    _RouteProfile,
    _Shipment,
)
from app.engines.ttce.rules import EXCLUDED_COST_ITEMS, TC_01, TC_02, TC_03, TC_05, ceil_div, round_half_up_bp
from app.engines.ttce.timeline import _window_status
from app.models.common import Basis, ChargeBasis, CostCategory, DisruptionKind

CHANGE_FEE_CODE = "change_fee"


@dataclass(frozen=True)
class _ChargeQuantities:
    pallets: int
    gross_kg: int
    containers: int
    shipments: int


@dataclass(frozen=True)
class _CostLine:
    code: str
    category: CostCategory
    charge_basis: ChargeBasis
    charge_quantity: int | None  # None for pct_of items and when quantities are unknown
    rate: int | Unknown
    rate_basis: Basis
    currency: str
    condition: str
    leg_index: int | None  # None for the profile-level change fee
    applied: bool | None  # None when the condition cannot be evaluated
    not_applied_reason: str | None
    amount: int | None  # None when not applied or unknown
    unknown_reason: str | None


@dataclass(frozen=True)
class _CostBreakdown:
    charge_quantities: _ChargeQuantities | None
    items: tuple[_CostLine, ...]  # empty when a quote replaced the modelled cost
    currency: str | None  # None when applicable items use mixed currencies
    total: int | None
    total_basis: Basis  # derived, a quote's basis, or unknown
    unknown_reason: str | None
    excluded_items: tuple[str, ...]
    quote_id: str | None  # the quote whose total replaced the modelled cost (TQ-01)


def _charge_quantities(shipment: _Shipment | None) -> _ChargeQuantities | None:
    """TC-01; None when the shipment quantity or packaging is unknown."""
    if shipment is None or shipment.quantity == UNKNOWN or shipment.packaging_profile == UNKNOWN:
        return None
    assert not isinstance(shipment.quantity, str) and not isinstance(shipment.packaging_profile, str)
    packaging = shipment.packaging_profile
    pallets = ceil_div(shipment.quantity, packaging.units_per_pallet)
    return _ChargeQuantities(
        pallets=pallets,
        gross_kg=pallets * packaging.gross_kg_per_pallet,
        containers=ceil_div(pallets, packaging.pallets_per_container),
        shipments=1,
    )


def _charge_quantity(charge_basis: ChargeBasis, quantities: _ChargeQuantities | None) -> int | None:
    if charge_basis == ChargeBasis.PER_SHIPMENT:
        return 1
    if quantities is None:
        return None
    return {
        ChargeBasis.PER_KG: quantities.gross_kg,
        ChargeBasis.PER_PALLET: quantities.pallets,
        ChargeBasis.PER_CONTAINER: quantities.containers,
    }[charge_basis]


def _condition_applies(
    item: _CostItem, leg_index: int, leg_start: int | None, disruptions: Sequence[_Disruption]
) -> tuple[bool | None, str | None]:
    """TC-03: (applies, reason); applies is None when the condition cannot be evaluated."""
    if item.condition == ALWAYS:
        return True, None
    element_id = item.condition.removeprefix(WHEN_DISRUPTION_ACTIVE)
    if leg_start is None:
        return None, f"the start of leg {leg_index} is unknown, so {item.condition} cannot be evaluated ({TC_03})"
    uncertain = False
    for disruption in disruptions:
        if disruption.element_id != element_id:
            continue
        status = _window_status(disruption.start_day, disruption.duration_days, leg_start)
        # A started closure of unknown duration counts as active (TC-03).
        if status == "active" or (status == "started_unknown_end" and disruption.kind == DisruptionKind.CLOSURE):
            return True, None
        if status == "started_unknown_end":
            uncertain = True
    if uncertain:
        return None, (
            f"a capacity restriction of unknown duration has started on {element_id}, so whether it is active "
            f"at the start of leg {leg_index} is unknown ({TC_03})"
        )
    return False, f"not applied: no closure or capacity restriction active on {element_id} at the start of leg {leg_index}"


def _line(
    item: _CostItem,
    leg_index: int | None,
    applied: bool | None,
    reason: str | None,
    quantity: int | None,
    amount: int | None,
) -> _CostLine:
    return _CostLine(
        code=item.code,
        category=item.category,
        charge_basis=item.charge_basis,
        charge_quantity=quantity,
        rate=item.rate,
        rate_basis=item.basis,
        currency=item.currency,
        condition=item.condition,
        leg_index=leg_index,
        applied=applied,
        not_applied_reason=reason if applied is False else None,
        amount=amount,
        unknown_reason=reason if applied is not False and amount is None else None,
    )


def _priced_line(
    item: _CostItem, leg_index: int, applied: bool | None, reason: str | None, quantities: _ChargeQuantities | None
) -> _CostLine:
    """TC-02 for a per_kg, per_pallet, per_container, or per_shipment item."""
    quantity = _charge_quantity(item.charge_basis, quantities)
    if applied is not True:
        return _line(item, leg_index, applied, reason, quantity, None)
    if item.rate == UNKNOWN:
        return _line(item, leg_index, True, f"rate unknown ({TC_02})", quantity, None)
    if quantity is None:
        return _line(item, leg_index, True, f"shipment quantity or packaging unknown ({TC_01})", None, None)
    assert not isinstance(item.rate, str)
    return _line(item, leg_index, True, None, quantity, item.rate * quantity)


def _percentage_line(
    item: _CostItem, leg_index: int, applied: bool | None, reason: str | None, lines: dict[str, _CostLine]
) -> _CostLine:
    """TC-02: round_half_up(sum of the referenced items that apply × bp / 10,000)."""
    if applied is not True:
        return _line(item, leg_index, applied, reason, None, None)
    if item.rate == UNKNOWN:
        return _line(item, leg_index, True, f"rate unknown ({TC_02})", None, None)
    referenced = [lines[code] for code in item.pct_of_codes]
    unresolved = [line.code for line in referenced if line.applied is not False and line.amount is None]
    if unresolved:
        return _line(item, leg_index, True, f"referenced item amount unknown: {', '.join(unresolved)} ({TC_02})", None, None)
    assert not isinstance(item.rate, str)
    base = sum(line.amount for line in referenced if line.amount is not None)
    return _line(item, leg_index, True, None, None, round_half_up_bp(base, item.rate))


def _change_fee_line(profile: _RouteProfile, is_current_plan: bool) -> _CostLine:
    """TC-04: applies to every alternative except the current plan."""
    fee = _CostItem(
        code=CHANGE_FEE_CODE,
        category=CostCategory.CHANGE_FEE,
        charge_basis=ChargeBasis.PER_SHIPMENT,
        rate=profile.change_fee,
        currency=profile.currency,
        basis=profile.change_fee_basis,
    )
    if is_current_plan:
        return _line(fee, None, False, "not applied: current plan", 1, None)
    if profile.change_fee == UNKNOWN:
        return _line(fee, None, True, f"change fee unknown ({TC_02})", 1, None)
    assert not isinstance(profile.change_fee, str)
    return _line(fee, None, True, None, 1, profile.change_fee)


def _cost_breakdown(
    profile: _RouteProfile,
    leg_start_hours: Sequence[int | None],
    shipment: _Shipment | None,
    disruptions: Sequence[_Disruption],
    is_current_plan: bool,
) -> _CostBreakdown:
    """TC-01 to TC-05 for one alternative."""
    quantities = _charge_quantities(shipment)
    located = [
        (index, start, item)
        for index, (leg, start) in enumerate(zip(profile.legs, leg_start_hours, strict=True), start=1)
        for item in leg.cost_items
    ]
    lines: dict[str, _CostLine] = {}
    for index, start, item in located:  # priced items first, so percentages can reference them
        if item.charge_basis != ChargeBasis.PCT_OF:
            applied, reason = _condition_applies(item, index, start, disruptions)
            lines[item.code] = _priced_line(item, index, applied, reason, quantities)
    for index, start, item in located:
        if item.charge_basis == ChargeBasis.PCT_OF:
            applied, reason = _condition_applies(item, index, start, disruptions)
            lines[item.code] = _percentage_line(item, index, applied, reason, lines)
    items = tuple(lines[item.code] for _, _, item in located) + (_change_fee_line(profile, is_current_plan),)

    applicable = [line for line in items if line.applied is not False]
    reasons = [f"{line.code}: {line.unknown_reason}" for line in applicable if line.amount is None]
    if quantities is None:
        reasons.append(f"shipment quantity or packaging unknown ({TC_01})")
    # Every applicable item must be in the alternative's currency (TC-05).
    currencies = sorted({line.currency for line in applicable} | {profile.currency})
    if len(currencies) > 1:
        reasons.append(f"mixed currencies: {', '.join(currencies)} ({TC_05})")
    currency = currencies[0] if len(currencies) == 1 else None
    known = not reasons
    return _CostBreakdown(
        charge_quantities=quantities,
        items=items,
        currency=currency,
        total=sum(line.amount for line in applicable if line.amount is not None) if known else None,
        total_basis=Basis.DERIVED if known else Basis.UNKNOWN,
        unknown_reason=None if known else "; ".join(reasons),
        excluded_items=EXCLUDED_COST_ITEMS,
        quote_id=None,
    )
