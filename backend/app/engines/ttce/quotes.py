"""TTCE quote rules TQ-01 to TQ-03 (spec §9.6; CLAUDE.md §4.5).

A quote is valid when analysis Day 1 lies inside its validity window. The
window is inclusive at both ends (P-23, owner-approved recommendation). A
quote whose window does not contain Day 1 is "expired" in the sense of TQ-02.
"""

from dataclasses import dataclass
from typing import Literal

from app.engines.ttce.cost import _CostBreakdown
from app.engines.ttce.inputs import UNKNOWN, _Quote
from app.engines.ttce.rules import EXCLUDED_COST_ITEMS, TQ_01, TQ_02, TQ_03

ANALYSIS_DAY = 1

QuoteOutcome = Literal["used", "expired_not_used", "used_validity_unknown"]


@dataclass(frozen=True)
class _QuoteUsage:
    quote_id: str
    outcome: QuoteOutcome
    replaced: tuple[Literal["cost", "transit"], ...]
    note: str  # the flag (TQ-02) or the uncertainty (TQ-03) to list; what was replaced otherwise


def _quote_usage(quote: _Quote) -> _QuoteUsage:
    replaced: tuple[Literal["cost", "transit"], ...] = ("cost",) + (
        ("transit",) if quote.quoted_transit_hours is not None else ()
    )
    if quote.validity == UNKNOWN:
        return _QuoteUsage(
            quote.quote_id, "used_validity_unknown", replaced,
            f"quote {quote.quote_id} has unknown validity; used and listed as an uncertainty ({TQ_03})",
        )
    valid_from, valid_until = quote.validity
    if not valid_from <= ANALYSIS_DAY <= valid_until:
        return _QuoteUsage(
            quote.quote_id, "expired_not_used", (),
            f"quote {quote.quote_id} not used: analysis Day {ANALYSIS_DAY} is outside its validity window "
            f"Days {valid_from} to {valid_until}; modelled values apply ({TQ_02})",
        )
    return _QuoteUsage(
        quote.quote_id, "used", replaced,
        f"quote {quote.quote_id} replaces the modelled {' and '.join(replaced)}" + (
            "; TT-01 to TT-07 not applied" if "transit" in replaced else ""
        ) + f" ({TQ_01})",
    )


def _quoted_cost(quote: _Quote) -> _CostBreakdown:
    """TQ-01: the quote's total replaces the modelled cost, with the quote's basis."""
    return _CostBreakdown(
        charge_quantities=None,
        items=(),
        currency=quote.currency,
        total=quote.total_amount,
        total_basis=quote.basis,
        unknown_reason=None,
        excluded_items=EXCLUDED_COST_ITEMS,
        quote_id=quote.quote_id,
    )
