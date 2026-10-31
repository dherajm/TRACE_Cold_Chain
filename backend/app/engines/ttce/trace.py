"""TTCE trace mapper (FR-TRC-01, FR-TRC-03; TT-00 to TT-10, TC-01 to TC-05, TQ-01 to TQ-03; contracts §4.4, §8.3).

Each draft lists the data inputs the kernel reads for its output, on the code
path taken (spec §7.1). Within a leg the walk reads, step by step:

- TT-01 / TT-05: every disruption's kind and element (the closure filter), and
  the window of every closure on the step's elements;
- TT-02 / TT-06: the same filter, the window of every restriction on the
  element, and, for the active one, its capacity and the element's table;
- TT-03: every weather condition's element, the window of those on the leg's
  departure node and segment, and, for the active one, its code, the leg mode,
  and the element's weather table;
- TT-04 / TT-07: the leg's travel and handling hours.

An adjustment reads the leg start, the earlier adjustments of its leg, and the
steps up to its own; the leg end (TT-07) reads all of them. When transit becomes
unknown, TT-08 reads the steps of the first unreached leg up to the failing one.
Repeated waits under one rule are separate outputs, keyed by their cause (T-4c).

The caller supplies the TtceResult prefix, so the TTCE never depends on where
its result sits in the run outputs.
"""

from collections.abc import Iterable, Sequence
from typing import Any

from app.engines.ttce.estimate import _Estimate, _TtceResult
from app.engines.ttce.inputs import ALWAYS, WHEN_DISRUPTION_ACTIVE
from app.engines.ttce.rules import (
    TC_01,
    TC_02,
    TC_03,
    TC_04,
    TC_05,
    TQ_01,
    TQ_02,
    TQ_03,
    TT_00,
    TT_01,
    TT_02,
    TT_03,
    TT_05,
    TT_06,
    TT_07,
    TT_08,
    TT_09,
    TT_10,
    TTCE_COST_VERSION,
    TTCE_QUOTE_VERSION,
    TTCE_TIME_VERSION,
)
from app.engines.ttce.timeline import _LegTimeline, _window_status
from app.models.common import Basis, ChargeBasis, DisruptionKind, json_pointer
from app.models.provenance import InputValue
from app.models.traces import Inputs, TraceDraft, value_of
from app.models.ttce_request import Disruption, Leg, RouteProfile, TtceRequest, WeatherCondition, _Record

QUANTITY_FOR = {ChargeBasis.PER_KG: "gross_kg", ChargeBasis.PER_PALLET: "pallets",
                ChargeBasis.PER_CONTAINER: "containers", ChargeBasis.PER_SHIPMENT: "shipments"}
STEPS = (TT_01, TT_02, TT_03, TT_05, TT_06)  # walk order within a leg, without TT-04 and TT-07
QUOTE_RULE = {"used": TQ_01, "expired_not_used": TQ_02, "used_validity_unknown": TQ_03}


class TtceOutputBlocked(ValueError):
    """An output cannot be represented until an open owner decision is made; nothing is invented."""


def version_of(rule_id: str) -> str:
    return {"TT": TTCE_TIME_VERSION, "TC": TTCE_COST_VERSION, "TQ": TTCE_QUOTE_VERSION}[rule_id[:2]]


class _AlternativeMapper:
    def __init__(self, request: TtceRequest, profile: RouteProfile, estimate: _Estimate, prefix: str) -> None:
        self.request, self.profile, self.estimate = request, profile, estimate
        self.base = prefix + json_pointer("alternatives", profile.profile_id)
        self.drafts: list[TraceDraft] = []
        self.values: dict[str, Any] = {}  # traced values by pointer, for run-output snapshots
        self.bases: dict[str, Basis] = {}

    def at(self, *tokens: str | int) -> str:
        return self.base + json_pointer(*(str(token) for token in tokens))

    def emit(self, pointer: str, inputs: Inputs, value: Any, basis: Basis | None = None, **intermediate: Any) -> None:
        self.drafts.append(TraceDraft(output_ref=pointer, rule_id=inputs.rule, rule_version=version_of(inputs.rule),
                                      inputs=inputs.items(), intermediate_values=intermediate))
        self.values[pointer] = value
        self.bases[pointer] = basis or (Basis.UNKNOWN if value is None else Basis.DERIVED)

    def read(self, inputs: Inputs, pointer: str) -> Inputs:
        """A run-output input: the snapshot of an output emitted earlier, with its basis."""
        return inputs.output(pointer, self.values[pointer], self.bases[pointer])

    # --- the walk ---------------------------------------------------------------------------------

    def leg_start(self, inputs: Inputs, index: int) -> Inputs:
        """Leg `index` (0-based) starts at the ready day or at the previous leg's end."""
        if index == 0:
            return inputs.value(self.request.ready_day)
        previous = self.at("legs", index - 1, "end_hour")
        if previous in self.values:
            return self.read(inputs, previous)
        return self.read(inputs, self.at("total_transit_hours"))  # never reached: transit stopped earlier

    def disruption_filter(self, inputs: Inputs) -> None:
        for disruption in self.request.disruptions:
            inputs.field(disruption, "kind").field(disruption, "element_id")

    def windows(self, inputs: Inputs, records: Iterable[Disruption | WeatherCondition]) -> None:
        for record in records:
            inputs.value(record.start_day).value(record.duration_days)

    def relevant(self, kind: DisruptionKind, element_ids: Sequence[str]) -> list[Disruption]:
        return [d for d in self.request.disruptions if d.kind == kind and d.element_id in element_ids]

    def step_inputs(self, leg: Leg, step: str, inputs: Inputs, t: int | None) -> None:
        """The data one walk step reads; `t` is the hour the step starts at (None if unknown)."""
        if step in (TT_01, TT_05):
            self.disruption_filter(inputs)
            elements = (leg.from_node, leg.segment_id) if step == TT_01 else (leg.to_node,)
            self.windows(inputs, self.relevant(DisruptionKind.CLOSURE, elements))
        elif step in (TT_02, TT_06):
            self.disruption_filter(inputs)
            element_id = leg.segment_id if step == TT_02 else leg.to_node
            restrictions = self.relevant(DisruptionKind.CAPACITY_RESTRICTION, (element_id,))
            self.windows(inputs, restrictions)
            active = [r for r in restrictions if t is not None
                      and _window_status(value_of(r.start_day), value_of(r.duration_days), t) == "active"]
            if len(active) == 1:
                inputs.value(active[0].capacity_pct)
                element = self.element(element_id)
                inputs.field(element, "capacity_delay_table")
        elif step == TT_03:
            for condition in self.request.weather_conditions:
                inputs.field(condition, "element_id")
            relevant = [c for c in self.request.weather_conditions if c.element_id in (leg.from_node, leg.segment_id)]
            self.windows(inputs, relevant)
            active = [c for c in relevant if t is not None
                      and _window_status(value_of(c.start_day), value_of(c.duration_days), t) == "active"]
            if len(active) == 1:
                inputs.field(active[0], "condition_code")
                inputs.field(self.profile, "legs", self.leg_position(leg), "mode")
                inputs.field(self.element(active[0].element_id), "weather_delay_table")
        elif step == TT_00:
            inputs.value(leg.travel_hours).value(leg.distance_km).value(leg.planning_speed_kmh)

    def element(self, element_id: str) -> _Record:
        return next(e for e in self.request.nodes + self.request.segments if e.element_id == element_id)

    def leg_position(self, leg: Leg) -> int:
        return next(i for i, candidate in enumerate(self.profile.legs) if candidate is leg)

    def travel(self, inputs: Inputs, index: int, leg: Leg, timed: _LegTimeline) -> None:
        if timed.travel_derived_by_tt00:
            self.read(inputs, self.at("legs", index, "travel_hours"))
        else:
            inputs.value(leg.travel_hours)

    def step_starts(self, timed: _LegTimeline) -> dict[str, int]:
        """The hour each walk step of a timed leg starts at."""
        t, starts = timed.start_hour, {}
        for step in STEPS:
            if step == TT_05:
                t += timed.travel_hours
            starts[step] = t
            t += sum(a.hours for a in timed.adjustments if a.rule_id == step)
        return starts

    def map_leg(self, index: int, timed: _LegTimeline) -> None:
        leg = self.profile.legs[index]
        if timed.travel_derived_by_tt00:
            self.emit(self.at("legs", index, "travel_hours"),
                      Inputs(TT_00).value(leg.distance_km).value(leg.planning_speed_kmh), timed.travel_hours)
        starts = self.step_starts(timed)
        earlier: list[str] = []
        for step in STEPS:
            t = starts[step]
            for adjustment in (a for a in timed.adjustments if a.rule_id == step):
                inputs = self.leg_start(Inputs(step), index)
                for pointer in earlier:
                    self.read(inputs, pointer)
                for seen in STEPS[: STEPS.index(step) + 1]:
                    self.step_inputs(leg, seen, inputs, starts[seen])
                if step in (TT_05, TT_06):
                    self.travel(inputs, index, leg, timed)
                pointer = self.at("legs", index, "adjustments", step, self.cause_key(adjustment), "hours")
                self.emit(pointer, inputs, adjustment.hours, starts_at_hour=t)
                earlier.append(pointer)
                t += adjustment.hours
        end = self.leg_start(Inputs(TT_07), index)
        for pointer in earlier:
            self.read(end, pointer)
        for step in STEPS:
            self.step_inputs(leg, step, end, starts[step])
        self.travel(end, index, leg, timed)
        end.value(leg.arrival_handling_hours)
        self.emit(self.at("legs", index, "end_hour"), end, timed.end_hour, start_hour=timed.start_hour,
                  duration_hours=timed.duration_hours, handling_hours=timed.handling_hours)

    def cause_key(self, adjustment: Any) -> str:
        if adjustment.rule_id == TT_03:
            return str(self.request.weather_conditions[adjustment.cause_index].element_id)
        return str(self.request.disruptions[adjustment.cause_index].disruption_id)

    def failing_leg_inputs(self, inputs: Inputs) -> None:
        """The reads of the first unreached leg, up to the step that made transit unknown."""
        index = len(self.estimate.legs)
        leg = self.profile.legs[index]
        self.leg_start(inputs, index)
        failing = self.estimate.transit_unknown_rule_id
        order = (TT_01, TT_02, TT_03, TT_00, TT_05, TT_06)
        for step in order[: order.index(failing) + 1] if failing in order else order:
            self.step_inputs(leg, step, inputs, None)
        if failing in (TT_02, TT_06):  # the hour is unknown here, so every restriction the step could read is listed
            element_id = leg.segment_id if failing == TT_02 else leg.to_node
            for restriction in self.relevant(DisruptionKind.CAPACITY_RESTRICTION, (element_id,)):
                inputs.value(restriction.capacity_pct)
            inputs.field(self.element(element_id), "capacity_delay_table")

    # --- quotes, transit, TCUs ------------------------------------------------------------------------

    def quote(self) -> Any:
        return next(q for q in self.request.quotes if q.profile_id == self.profile.profile_id)

    def map_quote(self) -> None:
        usage = self.estimate.quote_usage
        if usage is None:
            return
        quote = self.quote()
        inputs = Inputs(QUOTE_RULE[usage.outcome]).value(quote.validity).value(quote.quoted_transit_hours)
        for each in self.request.quotes:
            inputs.field(each, "profile_id")
        self.emit(self.at("quote_usage"), inputs, {"outcome": usage.outcome, "replaced": list(usage.replaced)},
                  analysis_day=1)

    def map_transit(self) -> None:
        e = self.estimate
        transit = self.at("total_transit_hours")
        if not e.tt_rules_applied:
            quote = self.quote()
            inputs = self.read(Inputs(TQ_01), self.at("quote_usage")).value(quote.quoted_transit_hours)
            self.emit(transit, inputs, e.total_transit_hours, basis=quote.basis)
        elif e.total_transit_hours is not None:
            last = self.at("legs", len(e.legs) - 1, "end_hour")
            self.emit(transit, self.read(Inputs(TT_08).value(self.request.ready_day), last), e.total_transit_hours)
        else:
            inputs = Inputs(TT_08).value(self.request.ready_day)
            self.failing_leg_inputs(inputs)
            self.emit(transit, inputs, None, unknown_at_leg=len(e.legs) + 1,
                      unknown_at_rule=e.transit_unknown_rule_id)
        for name in ("arrival_day", "arrival_hour_offset"):
            value = e.arrival_day if name == "arrival_day" else e.arrival_hour_offset
            self.emit(self.at(name), self.read(Inputs(TT_09).value(self.request.ready_day), transit), value)

    def profile_tcus(self) -> list[str]:
        return list(dict.fromkeys(leg.tcu_id for leg in self.profile.legs if leg.tcu_id is not None))

    def map_tcus(self) -> None:
        e = self.estimate
        if not e.tt_rules_applied:
            return  # placeholders: a quote supplied transit, so legs were not timed
        usage = dict(e.tcu_usage or ())
        for tcu in self.profile_tcus():
            inputs = Inputs(TT_10)
            for position, leg in enumerate(self.profile.legs):
                inputs.field(self.profile, "legs", position, "tcu_id")
            if e.total_transit_hours is None:
                self.read(inputs, self.at("total_transit_hours"))
            else:
                for position, leg in enumerate(self.profile.legs):
                    if leg.tcu_id == tcu:
                        self.read(self.leg_start(inputs, position), self.at("legs", position, "end_hour"))
            self.emit(self.at("tcu_usage", tcu), inputs, usage.get(tcu))

    # --- cost --------------------------------------------------------------------------------------------

    def map_cost(self) -> None:
        e = self.estimate
        assert e.cost is not None
        if e.cost.quote_id is not None:
            quote = self.quote()
            inputs = self.read(Inputs(TQ_01), self.at("quote_usage")).value(quote.total_amount)
            self.emit(self.at("cost", "total"), inputs, e.cost.total, basis=quote.basis, currency=e.cost.currency)
            return
        shipment = self.request.shipment
        if shipment is None:
            raise TtceOutputBlocked(
                f"{self.profile.profile_id}: the request has no shipment, so the charge quantities read no data input "
                "and their source cannot be determined (D-E2 open)")
        quantities = e.cost.charge_quantities
        known = quantities is not None
        pallets = self.at("cost", "charge_quantities", "pallets")
        self.emit(pallets, Inputs(TC_01).value(shipment.quantity).value(shipment.packaging_profile),
                  quantities.pallets if known else None)  # type: ignore[union-attr]
        for name in ("gross_kg", "containers"):
            self.emit(self.at("cost", "charge_quantities", name),
                      self.read(Inputs(TC_01), pallets).value(shipment.packaging_profile),
                      getattr(quantities, name) if known else None)
        self.emit(self.at("cost", "charge_quantities", "shipments"),
                  Inputs(TC_01).value(shipment.quantity).value(shipment.packaging_profile), 1)
        located = [(position, item) for position, leg in enumerate(self.profile.legs) for item in leg.cost_items]
        lines = e.cost.items
        # priced lines first, as the kernel prices them, so percentages can reference their amounts
        order = [i for i, (_, item) in enumerate(located) if item.charge_basis != ChargeBasis.PCT_OF]
        order += [i for i, (_, item) in enumerate(located) if item.charge_basis == ChargeBasis.PCT_OF]
        for i in order:
            position, item = located[i]
            self.map_line(i, lines[i], position, item.condition, item.rate, item.charge_basis, located)
        self.map_change_fee(len(located), lines[-1])
        total = Inputs(TC_05).field(self.profile, "currency")
        for name in ("pallets", "gross_kg", "containers", "shipments"):
            self.read(total, self.at("cost", "charge_quantities", name))
        for i, line in enumerate(lines):
            amount, applied = self.at("cost", "items", i, "amount"), self.at("cost", "items", i, "applied")
            self.read(total, amount if amount in self.values else applied)  # a placeholder is read through its cause
            if line.applied is not False and i < len(located):
                position, item = located[i]
                total.field(self.profile, *self.item_path(position, item.code), "currency")
        self.emit(self.at("cost", "total"), total, e.cost.total, currency=e.cost.currency)

    def item_path(self, position: int, code: str) -> tuple[str | int, ...]:
        items = self.profile.legs[position].cost_items
        return ("legs", position, "cost_items", next(i for i, c in enumerate(items) if c.code == code))

    def map_line(self, i: int, line: Any, position: int, condition: str, rate: "InputValue[Any]", basis: ChargeBasis,
                 located: Sequence[tuple[int, Any]]) -> None:
        applied = self.at("cost", "items", i, "applied")
        if condition != ALWAYS:
            inputs = Inputs(TC_03).field(self.profile, *self.item_path(position, line.code), "condition")
            starts = self.estimate_leg_starts()
            if starts[position] is None:
                self.read(inputs, self.at("total_transit_hours"))
            else:
                self.leg_start(inputs, position)
                element_id = condition.removeprefix(WHEN_DISRUPTION_ACTIVE)
                for disruption in self.request.disruptions:
                    inputs.field(disruption, "element_id")
                    if disruption.element_id == element_id:
                        inputs.field(disruption, "kind").value(disruption.start_day).value(disruption.duration_days)
            self.emit(applied, inputs, line.applied)
        if line.applied is not True:
            return  # the amount is a placeholder whose cause is the applied entry
        inputs = Inputs(TC_02).value(rate)
        if applied in self.values:
            self.read(inputs, applied)
        if basis == ChargeBasis.PCT_OF:
            inputs.field(self.profile, *self.item_path(position, line.code), "pct_of_codes")
            codes = next(item.pct_of_codes for _, item in located if item.code == line.code)
            for j, (_, other) in enumerate(located):
                if other.code in codes:
                    for name in ("amount", "applied"):
                        pointer = self.at("cost", "items", j, name)
                        if pointer in self.values:
                            self.read(inputs, pointer)
        else:
            self.read(inputs, self.at("cost", "charge_quantities", QUANTITY_FOR[basis]))
        self.emit(self.at("cost", "items", i, "amount"), inputs, line.amount)

    def map_change_fee(self, i: int, line: Any) -> None:
        applied = self.at("cost", "items", i, "applied")
        inputs = Inputs(TC_04).field(self.profile, "profile_id").value(self.request.current_plan_profile_id)
        self.emit(applied, inputs, line.applied)
        if line.applied is True:
            self.emit(self.at("cost", "items", i, "amount"),
                      self.read(Inputs(TC_02).value(self.profile.change_fee), applied), line.amount)

    def estimate_leg_starts(self) -> list[int | None]:
        """Each profile leg's start hour: known for timed legs and the first unreached leg, None after it."""
        e = self.estimate
        starts: list[int | None] = [timed.start_hour for timed in e.legs]
        if len(starts) < len(self.profile.legs):
            starts.append(e.legs[-1].end_hour if e.legs else (value_of(self.request.ready_day) - 1) * 24)
        return starts + [None] * (len(self.profile.legs) - len(starts))

    def map(self) -> list[TraceDraft]:
        e = self.estimate
        if e.cost is None:
            return []  # excluded: every value is a not-applicable placeholder
        self.map_quote()
        if e.tt_rules_applied:
            for index, timed in enumerate(e.legs):
                self.map_leg(index, timed)
        self.map_transit()
        self.map_tcus()
        self.map_cost()
        return self.drafts


def ttce_trace_drafts(request: TtceRequest, result: _TtceResult, *, prefix: str) -> list[TraceDraft]:
    """Drafts for every TTCE output under `prefix` (the TtceResult's position), alternatives by profile_id."""
    profiles = {profile.profile_id: profile for profile in request.route_profiles}
    drafts: list[TraceDraft] = []
    for estimate in result.alternatives:
        drafts += _AlternativeMapper(request, profiles[estimate.profile_id], estimate, prefix).map()
    return drafts
