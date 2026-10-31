"""Contract boundary of the TTCE (AGENT_CONTRACTS.md §4.3, §4.4, §8.3).

`to_kernel_request` turns a validated `TtceRequest` into the kernel's private
request; `run_ttce_request` runs the unchanged kernel. `ttce_trace_drafts` (in
`trace`) describes the outputs; once the caller has built the run's trace from
them, `ttce_result` assembles the contract-facing `TtceResult`:

- traced values carry their entry's provenance;
- a candidate's copies are aliases (not built here); a charge quantity on a
  cost line is an alias of the breakdown's charge quantity;
- untimed travel hours and cost rates echo their inputs;
- the values of an excluded alternative are not applicable, the TCU usage of an
  alternative whose transit a quote supplied is unknown, and the amount of a line
  that is not applied (or whose condition cannot be evaluated) is a placeholder;
  each placeholder names its cause.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.engines.ttce.estimate import _Estimate, _run_kernel, _TtceResult
from app.engines.ttce.inputs import (
    UNKNOWN,
    _CapacityThreshold,
    _CostItem,
    _Disruption,
    _Element,
    _Leg,
    _PackagingProfile,
    _Quote,
    _RouteProfile,
    _Shipment,
    _TtceRequest,
    _WeatherCondition,
    _WeatherDelay,
)
from app.engines.ttce.rules import EXCLUDED_COST_ITEMS, TT_03, TTCE_COST_VERSION, TTCE_QUOTE_VERSION, TTCE_TIME_VERSION
from app.engines.ttce.trace import QUANTITY_FOR
from app.models.common import Basis, ChargeBasis, ContractModel, Money, Source, json_pointer
from app.models.provenance import InputValue, SupportingInput, TracedValue, propagate_source
from app.models.traces import Inputs, TraceEntry, echo_from, placeholder_from, run_output_input, traced_from_entry, value_of
from app.models.transport import (
    Adjustment,
    ChargeQuantities,
    CostBreakdown,
    CostLine,
    LegTimeline,
    NotModelledNote,
    QuoteUsage,
    TransportEstimate,
    TtceResult,
    TtceVersions,
    UnavailableMode,
)
from app.models.ttce_request import CostItem, NetworkElement, RouteProfile, TtceRequest, _Record

# Unit strings follow the owner-approved P-06 vocabulary; counts it does not name have no unit.
HOURS, DAY, MINOR_UNITS, KG = "hours", "day", "minor_units", "kg"


# --- Input: contract request -> kernel request ---------------------------------------------------------


def _element(element: NetworkElement) -> _Element:
    return _Element(
        element_id=element.element_id,
        capacity_delay_table=None if element.capacity_delay_table is None else tuple(
            _CapacityThreshold(row.min_pct, row.added_hours) for row in element.capacity_delay_table),
        weather_delay_table=None if element.weather_delay_table is None else tuple(
            _WeatherDelay(row.mode, row.condition_code, row.added_hours) for row in element.weather_delay_table),
    )


def _cost_item(item: CostItem) -> _CostItem:
    return _CostItem(code=item.code, category=item.category, charge_basis=item.charge_basis,
                     rate=value_of(item.rate), currency=item.currency, basis=item.rate.basis,
                     pct_of_codes=tuple(item.pct_of_codes), condition=item.condition)


def _profile(profile: RouteProfile) -> _RouteProfile:
    return _RouteProfile(
        profile_id=profile.profile_id, origin_node=profile.origin_node, destination_node=profile.destination_node,
        mode_class=profile.mode_class,
        legs=tuple(
            _Leg(from_node=leg.from_node, to_node=leg.to_node, segment_id=leg.segment_id, mode=leg.mode,
                 arrival_handling_hours=value_of(leg.arrival_handling_hours), carrier_id=leg.carrier_id,
                 tcu_id=leg.tcu_id,
                 travel_hours=None if leg.travel_hours is None else value_of(leg.travel_hours),
                 distance_km=None if leg.distance_km is None else value_of(leg.distance_km),
                 planning_speed_kmh=None if leg.planning_speed_kmh is None else value_of(leg.planning_speed_kmh),
                 cost_items=tuple(_cost_item(item) for item in leg.cost_items))
            for leg in profile.legs),
        currency=profile.currency, change_fee=value_of(profile.change_fee), change_fee_basis=profile.change_fee.basis,
    )


def to_kernel_request(request: TtceRequest) -> _TtceRequest:
    shipment = request.shipment
    packaging = None if shipment is None else value_of(shipment.packaging_profile)
    return _TtceRequest(
        ready_day=value_of(request.ready_day),
        current_node=value_of(request.current_node),
        destination_node=value_of(request.destination_node),
        route_profiles=tuple(_profile(profile) for profile in request.route_profiles),
        current_plan_profile_id=None if request.current_plan_profile_id is None else value_of(request.current_plan_profile_id),
        mode_selection=tuple(request.mode_selection.value),  # type: ignore[arg-type]
        excluded_profile_ids=tuple(value_of(request.excluded_profile_ids)),
        nodes=tuple(_element(node) for node in request.nodes),
        segments=tuple(_element(segment) for segment in request.segments),
        disruptions=tuple(
            _Disruption(d.disruption_id, d.kind, d.element_id, value_of(d.start_day), value_of(d.duration_days),
                        None if d.capacity_pct is None else value_of(d.capacity_pct))
            for d in request.disruptions),
        weather_conditions=tuple(
            _WeatherCondition(c.element_id, value_of(c.start_day), value_of(c.duration_days), c.condition_code)
            for c in request.weather_conditions),
        shipment=None if shipment is None else _Shipment(
            quantity=value_of(shipment.quantity),
            packaging_profile=UNKNOWN if packaging == UNKNOWN else _PackagingProfile(**packaging)),
        quotes=tuple(
            _Quote(quote_id=q.quote_id, profile_id=q.profile_id,
                   validity=UNKNOWN if value_of(q.validity) == UNKNOWN else (
                       value_of(q.validity)["valid_from_day"], value_of(q.validity)["valid_until_day"]),
                   total_amount=value_of(q.total_amount)["amount_minor"], currency=value_of(q.total_amount)["currency"],
                   basis=q.basis,
                   quoted_transit_hours=None if q.quoted_transit_hours is None else value_of(q.quoted_transit_hours))
            for q in request.quotes),
    )


def run_ttce_request(request: TtceRequest) -> _TtceResult:
    """Raises `TtcePreconditionViolated` when a precondition the orchestrator guarantees is broken."""
    return _run_kernel(to_kernel_request(request))


def ttce_input_sources(request: TtceRequest) -> dict[tuple[str, str], Source]:
    """The `input_sources` map for `build_trace`: each input record's source, never assumed."""
    sources: dict[tuple[str, str], Source] = {}

    def add(kind: str, ref_id: str, source: Source) -> None:
        if sources.setdefault((kind, ref_id), source) != source:
            raise ValueError(f"{kind} {ref_id!r} is given two sources")

    def walk(node: Any) -> None:
        if isinstance(node, (InputValue, _Record)):
            add(node.ref.kind, node.ref.id, node.source)
        if isinstance(node, ContractModel):
            for name in type(node).model_fields:
                walk(getattr(node, name))
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(request)
    return sources


# --- Output: kernel result + trace -> contract result ------------------------------------------------------


class _Assembly:
    def __init__(self, request: TtceRequest, entries: Mapping[str, TraceEntry], prefix: str) -> None:
        self.request, self.entries, self.prefix = request, entries, prefix
        self.sources = ttce_input_sources(request)
        self.collected: list[TracedValue[Any]] = []

    def keep(self, value: "TracedValue[Any]") -> "TracedValue[Any]":
        self.collected.append(value)
        return value

    def traced(self, pointer: str, value: Any, unit: str | None, basis: Basis = Basis.DERIVED,
               unknown_reason: str | None = None) -> "TracedValue[Any]":
        known = value is not None
        return self.keep(traced_from_entry(self.entries[pointer], value, unit=unit,
                                           basis=basis if known else Basis.UNKNOWN,
                                           unknown_reason=None if known else unknown_reason))

    def cause_source(self, cause: Sequence[SupportingInput]) -> Source:
        found = []
        for item in cause:
            if item.ref.kind == "run_output":
                found.append(self.entries[item.ref.path or ""].source)
            elif item.ref.kind != "config":
                found.append(self.sources[(item.ref.kind, item.ref.id)])
        return propagate_source(found)

    def placeholder(self, cause: list[SupportingInput], unit: str | None, unknown_reason: str | None = None
                    ) -> "TracedValue[Any]":
        return self.keep(placeholder_from(cause, source=self.cause_source(cause), unit=unit, unknown_reason=unknown_reason))

    def echo(self, value: "InputValue[Any]", unit: str | None) -> "TracedValue[Any]":
        return self.keep(echo_from(value.ref, value=value_of(value), unit=unit, basis=value.basis, source=value.source))

    def read(self, pointer: str, value: Any) -> SupportingInput:
        """A placeholder's cause that is a traced output, with the value it holds."""
        basis = Basis.UNKNOWN if value is None else Basis.DERIVED
        return run_output_input(pointer, basis=basis, value=value, rule_ids=[])


class _EstimateAssembly(_Assembly):
    def __init__(self, request: TtceRequest, entries: Mapping[str, TraceEntry], prefix: str,
                 profile: RouteProfile, estimate: _Estimate) -> None:
        super().__init__(request, entries, prefix)
        self.profile, self.estimate = profile, estimate
        self.base = prefix + json_pointer("alternatives", profile.profile_id)

    def at(self, *tokens: str | int) -> str:
        return self.base + json_pointer(*(str(token) for token in tokens))

    def quote(self) -> Any:
        return next(q for q in self.request.quotes if q.profile_id == self.profile.profile_id)

    def excluded(self) -> TransportEstimate:
        e, profile = self.estimate, self.profile
        if profile.profile_id in value_of(self.request.excluded_profile_ids):
            cause = Inputs("cause").value(self.request.excluded_profile_ids).items()
        else:
            cause = Inputs("cause").value(self.request.mode_selection).field(profile, "mode_class").items()
        cause = [SupportingInput(ref=c.ref, basis=c.basis, value=c.value, rule_ids=[]) for c in cause]
        values = {name: self.placeholder(cause, unit) for name, unit in
                  (("total_transit_hours", HOURS), ("arrival_day", DAY), ("arrival_hour_offset", HOURS))}
        return self.estimate_model(legs=[], tcu_usage={}, cost=None, **values)

    def leg(self, index: int, timed: Any) -> LegTimeline:
        leg = self.profile.legs[index]
        adjustments: dict[str, dict[str, Adjustment]] = {}
        for sequence, adjustment in enumerate(timed.adjustments):
            if adjustment.rule_id == TT_03:
                condition = self.request.weather_conditions[adjustment.cause_index]
                cause, disruption_id, code = condition.element_id, None, condition.condition_code
            else:
                cause = self.request.disruptions[adjustment.cause_index].disruption_id
                disruption_id, code = cause, None
            hours = self.traced(self.at("legs", index, "adjustments", adjustment.rule_id, cause, "hours"), adjustment.hours, HOURS)
            adjustments.setdefault(adjustment.rule_id, {})[cause] = Adjustment(
                sequence=sequence, element_id=adjustment.element_id, disruption_id=disruption_id,
                condition_code=code, hours=hours)
        travel = (self.traced(self.at("legs", index, "travel_hours"), timed.travel_hours, HOURS)
                  if timed.travel_derived_by_tt00 else self.echo(leg.travel_hours, HOURS))  # type: ignore[arg-type]
        return LegTimeline(
            leg_index=timed.leg_index, from_node=timed.from_node, to_node=timed.to_node, segment_id=timed.segment_id,
            mode=timed.mode, carrier_id=timed.carrier_id, tcu_id=timed.tcu_id, adjustments=adjustments,  # type: ignore[arg-type]
            travel_hours=travel, travel_derived_by_tt00=timed.travel_derived_by_tt00,
            handling_hours=timed.handling_hours, start_hour=timed.start_hour,
            end_hour=self.traced(self.at("legs", index, "end_hour"), timed.end_hour, HOURS),
            duration_hours=timed.duration_hours,
        )

    def tcu_usage(self) -> dict[str, TracedValue[Any]]:
        e = self.estimate
        tcus = list(dict.fromkeys(leg.tcu_id for leg in self.profile.legs if leg.tcu_id is not None))
        if not e.tt_rules_applied:
            quote = self.quote()
            usage = e.quote_usage
            assert usage is not None
            cause = [self.read(self.at("quote_usage"), {"outcome": usage.outcome, "replaced": list(usage.replaced)}),
                     SupportingInput(ref=quote.quoted_transit_hours.ref, basis=quote.quoted_transit_hours.basis,
                                     value=value_of(quote.quoted_transit_hours), rule_ids=[])]
            return {tcu: self.placeholder(cause, HOURS, e.tcu_usage_unknown_reason) for tcu in tcus}
        usage = dict(e.tcu_usage or ())
        return {tcu: self.traced(self.at("tcu_usage", tcu), usage.get(tcu), HOURS, unknown_reason=e.tcu_usage_unknown_reason)
                for tcu in tcus}

    def money(self, amount: int | None, currency: str | None) -> Money | None:
        return None if amount is None or currency is None else Money(amount_minor=amount, currency=currency)

    def cost(self) -> CostBreakdown:
        breakdown = self.estimate.cost
        assert breakdown is not None
        if breakdown.quote_id is not None:
            quote = self.quote()
            total = self.traced(self.at("cost", "total"), self.money(breakdown.total, breakdown.currency), MINOR_UNITS,
                                basis=quote.basis, unknown_reason=breakdown.unknown_reason)
            return CostBreakdown(currency=breakdown.currency, charge_quantities=None, items=[], total=total,
                                 excluded_items=list(EXCLUDED_COST_ITEMS), quote_id=breakdown.quote_id)
        known = breakdown.charge_quantities
        reason = "shipment quantity or packaging unknown (TC-01)"
        quantities = ChargeQuantities(
            pallets=self.traced(self.at("cost", "charge_quantities", "pallets"),
                                known.pallets if known else None, None, unknown_reason=reason),
            gross_kg=self.traced(self.at("cost", "charge_quantities", "gross_kg"),
                                 known.gross_kg if known else None, KG, unknown_reason=reason),
            containers=self.traced(self.at("cost", "charge_quantities", "containers"),
                                   known.containers if known else None, None, unknown_reason=reason),
            shipments=self.traced(self.at("cost", "charge_quantities", "shipments"), 1, None),
        )
        items = [item for leg in self.profile.legs for item in leg.cost_items]
        lines = [self.line(i, line, items[i] if i < len(items) else None, quantities)
                 for i, line in enumerate(breakdown.items)]
        total = self.traced(self.at("cost", "total"), self.money(breakdown.total, breakdown.currency), MINOR_UNITS,
                            unknown_reason=breakdown.unknown_reason)
        return CostBreakdown(currency=breakdown.currency, charge_quantities=quantities, items=lines, total=total,
                             excluded_items=list(EXCLUDED_COST_ITEMS), quote_id=None)

    def line(self, i: int, line: Any, item: CostItem | None, quantities: ChargeQuantities) -> CostLine:
        rate = item.rate if item is not None else self.profile.change_fee
        applied_pointer = self.at("cost", "items", i, "applied")
        applied_traced = applied_pointer in self.entries
        own: list[TracedValue[Any]] = []
        charge = None
        if line.charge_basis != ChargeBasis.PCT_OF:
            charge = getattr(quantities, QUANTITY_FOR[line.charge_basis])  # an alias: the same value
        if line.applied is True:
            amount = self.traced(self.at("cost", "items", i, "amount"), self.money(line.amount, line.currency),
                                 MINOR_UNITS, unknown_reason=line.unknown_reason)
        else:
            amount = self.placeholder([self.read(applied_pointer, line.applied)], MINOR_UNITS,
                                      None if line.applied is False else line.unknown_reason)
        own.append(amount)
        sources = [value.source for value in own + ([charge] if charge is not None else [])] + [rate.source]
        if applied_traced:
            sources.append(self.entries[applied_pointer].source)
        return CostLine(
            code=line.code, category=line.category, charge_basis=line.charge_basis, condition=line.condition,
            leg_index=line.leg_index, charge_quantity=charge, rate=rate, applied=line.applied,
            not_applied_reason=line.not_applied_reason, amount=amount, source=propagate_source(sources),
        )

    def estimate_model(self, *, legs: list[LegTimeline], tcu_usage: dict[str, Any], cost: CostBreakdown | None,
                       **values: "TracedValue[Any]") -> TransportEstimate:
        e = self.estimate
        usage = e.quote_usage
        quote_usage = None if usage is None else QuoteUsage(quote_id=usage.quote_id, outcome=usage.outcome,
                                                            replaced=list(usage.replaced), note=usage.note)
        notes = sorted((NotModelledNote(rule_id=n.rule_id, element_id=n.element_id, mode=n.mode,  # type: ignore[arg-type]
                                        condition_code=n.condition_code, text=n.text) for n in e.not_modelled_notes),
                       key=lambda n: (n.element_id, n.mode, n.condition_code))
        sources = [value.source for value in self.collected]
        if cost is not None:
            sources += [line.source for line in cost.items]
        return TransportEstimate(
            profile_id=e.profile_id, mode_class=e.mode_class, is_current_plan=e.is_current_plan, status=e.status,
            status_reason=e.status_reason, legs=legs, calendar_arrival_utc=None, tcu_usage=tcu_usage, cost=cost,
            not_modelled_notes=notes, quote_usage=quote_usage, tt_rules_applied=e.tt_rules_applied,
            source=propagate_source(sources), **values,
        )

    def build(self) -> TransportEstimate:
        e = self.estimate
        if e.cost is None:
            return self.excluded()
        legs = [self.leg(index, timed) for index, timed in enumerate(e.legs)] if e.tt_rules_applied else []
        transit_basis = e.transit_basis if e.transit_basis is not None else Basis.UNKNOWN
        values = {
            "total_transit_hours": self.traced(self.at("total_transit_hours"), e.total_transit_hours, HOURS,
                                               basis=transit_basis, unknown_reason=e.status_reason),
            "arrival_day": self.traced(self.at("arrival_day"), e.arrival_day, DAY, unknown_reason=e.status_reason),
            "arrival_hour_offset": self.traced(self.at("arrival_hour_offset"), e.arrival_hour_offset, HOURS,
                                               unknown_reason=e.status_reason),
        }
        return self.estimate_model(legs=legs, tcu_usage=self.tcu_usage(), cost=self.cost(), **values)


def ttce_result(request: TtceRequest, result: _TtceResult, entries: Mapping[str, TraceEntry], *, prefix: str) -> TtceResult:
    """The TTCE's outputs at `prefix`, each traced value carrying its entry in `entries` (by output_ref)."""
    profiles = {profile.profile_id: profile for profile in request.route_profiles}
    return TtceResult(
        alternatives={e.profile_id: _EstimateAssembly(request, entries, prefix, profiles[e.profile_id], e).build()
                      for e in result.alternatives},
        unavailable_modes={m.mode_class: UnavailableMode(mode_class=m.mode_class, reason=m.reason)
                           for m in result.unavailable_modes},
        versions=TtceVersions(ttce_time_version=TTCE_TIME_VERSION, ttce_cost_version=TTCE_COST_VERSION,
                              ttce_quote_version=TTCE_QUOTE_VERSION),
    )
