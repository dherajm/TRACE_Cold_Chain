"""`transport_disruption` dossier content: the material claims of sections 3 and 4 (spec §7.7; contracts §3.6, §10.3).

One claim per atomic value (P-51), each carrying the value and its provenance:

- section 3: the current plan's arrival and every metric of the baseline
  inventory impact, or one "Unknown" claim naming why the impact is unknown;
- section 4: for each transport alternative, its transit hours, arrival day and
  hour, cost total, and each applied cost line; for each supply option, its
  quantity, arrival day, and cost, echoed from its record (D1; a user-entered
  or scenario-fact option only: an adapter `profile_parameter` option has no
  claim reference kind, so its dossier is blocked until that is decided); for each
  candidate, its resulting unmet demand, stock-out and breach days, and its rank.

A value that is not applicable (an excluded alternative) is not a material
claim: section 4 shows its status and reason instead. Aliases are claimed once,
at the TTCE or Clock value they repeat.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.analyzers.transport_disruption.schema import INPUT_SCHEMA
from app.models.common import Basis, CandidateKind, ClaimKind
from app.models.dossier import MaterialClaim
from app.models.dossier_document import ClosureResolver, DossierBlocked, describe, output_claim, statement_claim, value_claim
from app.models.inventory import InventoryImpact, UnknownInventoryImpact
from app.models.output_layout import candidate
from app.models.provenance import InputRef, TracedValue
from app.models.recovery import PlannerResult
from app.models.routing import InputSchemaField
from app.models.supply import SupplyOption
from app.models.traces import TraceEntry, echo_from
from app.models.transport import TtceResult

IMPACT_FIELDS: tuple[tuple[str, ClaimKind, str], ...] = (
    ("days_of_cover", ClaimKind.DURATION, "Days of cover"),
    ("breach_day", ClaimKind.DATE, "Safety-stock breach day"),
    ("stockout_day", ClaimKind.DATE, "Stock-out day"),
    ("last_fully_covered_day", ClaimKind.DATE, "Last fully covered day"),
    ("uncovered_days", ClaimKind.DURATION, "Uncovered days before arrival"),
    ("total_unmet_demand", ClaimKind.QUANTITY, "Unmet demand before arrival"),
    ("min_end_of_day_inventory", ClaimKind.QUANTITY, "Minimum end-of-day inventory"),
    ("extra_to_avoid_stockout/quantity", ClaimKind.QUANTITY, "Extra units to avoid a stock-out"),
    ("extra_to_avoid_stockout/needed_by_day", ClaimKind.DATE, "Needed by (avoid a stock-out)"),
    ("extra_to_maintain_safety_stock/quantity", ClaimKind.QUANTITY, "Extra units to maintain safety stock"),
    ("extra_to_maintain_safety_stock/needed_by_day", ClaimKind.DATE, "Needed by (maintain safety stock)"),
)


# Claim kind of a numeric scenario input in section 1, by the unit it is measured in (P-06 vocabulary).
_UNIT_KINDS = {"inventory_units": ClaimKind.QUANTITY, "inventory_units_per_day": ClaimKind.QUANTITY,
               "hours": ClaimKind.DURATION, "minor_units": ClaimKind.COST}


def fact_claim_kinds(schema: tuple[InputSchemaField, ...] = INPUT_SCHEMA) -> dict[str, ClaimKind]:
    """The section 1 claim kind of each numeric input, by name, from the input schema.

    The unit `day` serves both a day number and a count of days, so the field type decides:
    type `day` is a date (an arrival or ready day); an integer in `day` is a duration (a delay).
    Receipts are claimed per day and quantity by the Dossier Builder.
    """
    kinds: dict[str, ClaimKind] = {}
    for field in schema:
        if field.type == "day":
            kinds[field.name] = ClaimKind.DATE
        elif field.unit == "day" and field.type == "integer":
            kinds[field.name] = ClaimKind.DURATION
        elif field.unit in _UNIT_KINDS and field.type != "receipts":
            kinds[field.name] = _UNIT_KINDS[field.unit]
    return kinds


def _impact_value(impact: InventoryImpact, field: str) -> "TracedValue[Any]":
    node: Any = impact
    for part in field.split("/"):
        node = getattr(node, part)
    return node  # type: ignore[no-any-return]


def _claimable(value: "TracedValue[Any]") -> bool:
    return value.null_meaning != "not_applicable"


def transport_dossier_claims(
    *, baseline_arrival: "TracedValue[Any]", baseline_impact: InventoryImpact | UnknownInventoryImpact,
    transport: TtceResult | None, recovery: PlannerResult, entries: Mapping[str, TraceEntry], resolve: ClosureResolver,
    supply_options: Sequence[SupplyOption] = (),
) -> list[MaterialClaim]:
    claims = [value_claim(section=3, kind=ClaimKind.DATE, key="baseline_arrival",
                          text=f"Current-plan arrival: {describe(baseline_arrival)}", value=baseline_arrival, resolve=resolve)]
    if isinstance(baseline_impact, InventoryImpact):
        for field, kind, label in IMPACT_FIELDS:
            value = _impact_value(baseline_impact, field)
            claims.append(value_claim(section=3, kind=kind, key=f"baseline_impact/{field}",
                                      text=f"{label}: {describe(value)}", value=value, resolve=resolve))
    else:
        claims.append(statement_claim(
            section=3, kind=ClaimKind.QUANTITY, key="baseline_impact", basis=Basis.UNKNOWN, source=baseline_impact.source,
            text=f"Baseline inventory impact: Unknown ({baseline_impact.reason})",
            inputs=baseline_impact.supporting_inputs, resolve=resolve))

    for pid, estimate in sorted((transport.alternatives if transport else {}).items()):
        values: list[tuple[str, ClaimKind, str, TracedValue[Any]]] = [
            ("total_transit_hours", ClaimKind.DURATION, "transit", estimate.total_transit_hours),
            ("arrival_day", ClaimKind.DATE, "arrival day", estimate.arrival_day),
            ("arrival_hour_offset", ClaimKind.TIME, "arrival hour", estimate.arrival_hour_offset),
        ]
        if estimate.cost is not None:
            values.append(("cost/total", ClaimKind.COST, "cost", estimate.cost.total))
            values += [(f"cost/items/{i}/amount", ClaimKind.COST, f"cost line {line.code}", line.amount)
                       for i, line in enumerate(estimate.cost.items) if line.applied is True]
        for field, kind, label, value in values:
            if _claimable(value):
                claims.append(value_claim(section=4, kind=kind, key=f"{pid}/{field}",
                                          text=f"{pid} {label}: {describe(value)}", value=value, resolve=resolve))

    options = {option.option_id: option for option in supply_options}
    for cid, evaluation in sorted(recovery.candidates.items()):
        if evaluation.candidate_kind == CandidateKind.SUPPLY_OPTION:
            option = options[cid]
            if option.ref.kind != "fact":
                raise DossierBlocked(
                    f"{cid}: an adapter supply option's values are read from a profile_parameter, which no claim "
                    "reference kind cites (D1 keeps ClaimReferences unchanged); an owner decision is needed")
            quantity = echo_from(InputRef(kind=option.ref.kind, id=option.ref.id, path=(option.ref.path or "") + "/quantity"),
                                 value=option.quantity,
                                 unit="inventory_units", basis=option.basis, source=option.source)
            for field, kind, label, value in (("quantity", ClaimKind.QUANTITY, "quantity", quantity),
                                              ("arrival_day", ClaimKind.DATE, "arrival day", evaluation.arrival_day),
                                              ("cost", ClaimKind.COST, "cost", evaluation.cost)):
                claims.append(value_claim(section=4, kind=kind, key=f"{cid}/{field}",
                                          text=f"{cid} {label}: {describe(value)}", value=value, resolve=resolve))
        for field, kind, label in (("resulting_total_unmet_demand", ClaimKind.QUANTITY, "unmet demand before arrival"),
                                   ("resulting_stockout_day", ClaimKind.DATE, "stock-out day"),
                                   ("resulting_breach_day", ClaimKind.DATE, "safety-stock breach day")):
            value = getattr(evaluation, field)
            if _claimable(value) and value.trace_id is None:  # an alias is claimed once, at the Clock value
                claims.append(value_claim(section=4, kind=kind, key=f"{cid}/{field}",
                                          text=f"{cid} {label}: {describe(value)}", value=value, resolve=resolve))
        impact = evaluation.inventory_impact
        if isinstance(impact, InventoryImpact):
            for field, kind, label in (("total_unmet_demand", ClaimKind.QUANTITY, "unmet demand before arrival"),
                                       ("stockout_day", ClaimKind.DATE, "stock-out day"),
                                       ("breach_day", ClaimKind.DATE, "safety-stock breach day")):
                value = _impact_value(impact, field)
                claims.append(value_claim(section=4, kind=kind, key=f"{cid}/inventory_impact/{field}",
                                          text=f"{cid} {label}: {describe(value)}", value=value, resolve=resolve))
        claims.append(rank_claim(4, cid, evaluation.rank, evaluation.not_ranked_reason, entries, resolve))
    return claims


def rank_claim(section: int, cid: str, rank: int | None, reason: str | None, entries: Mapping[str, TraceEntry],
               resolve: ClosureResolver) -> MaterialClaim:
    """A candidate's rank (REC-RANK-07)."""
    text = f"{cid} rank: {rank}" if rank is not None else f"{cid} rank: not ranked ({reason})"
    return output_claim(section=section, kind=ClaimKind.NUMBER, key=f"{cid}/rank", text=text,
                        pointer=candidate(cid, "rank"), value=rank, entries=entries, resolve=resolve)
