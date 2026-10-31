"""Contract-facing TTCE input (AGENT_CONTRACTS.md §4.3; spec §7.6, §9.6).

Every numeric field is an `InputValue`, so an override keeps its own basis
(FR-WS-03). The scenario values the TTCE rules read are `InputValue`s too:
the ready day, the origin and destination, the current plan, the mode
selection, and the excluded profiles (C-10: supporting inputs are every data
value the applied rules read). Each network or event record (route profile,
node or segment, disruption, weather condition, quote) carries one record-level
`ref`, `basis`, and `source`; its plain fields (IDs, codes, delay tables) are
referenced by an RFC 6901 path into that record (P-07).

"unknown" is accepted only where spec §7.6 allows it: a disruption's duration,
a cost rate, a change fee, the shipment quantity or packaging, and a quote's
validity.
"""

import re
from typing import Annotated, Any, Literal, Self

from pydantic import Field, Strict, model_validator

from app.models.common import (
    Basis,
    CapacityPct,
    ChargeBasis,
    ContractModel,
    CostCategory,
    CurrencyCode,
    Day,
    DisruptionKind,
    Hours,
    Key,
    LegMode,
    ModeClass,
    Money,
    Source,
)
from app.models.provenance import InputRef, InputValue, reject_workflow_source

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]
Count = Annotated[int, Strict(), Field(ge=0)]  # a non-negative integer: minor units, basis points, km, days
Positive = Annotated[int, Strict(), Field(ge=1)]


def _known(name: str, value: "InputValue[Any] | None") -> None:
    if value is not None and value.value == "unknown":
        raise ValueError(f"{name} must be known (spec §7.6 allows no unknown here)")


class _Record(ContractModel):
    """A record whose plain fields are referenced through its own `ref`.

    The ref names the whole record, or, for a member of a list-valued fact (such
    as one of the scenario's `disruptions`), that member by its index ("/0"):
    the member's fields are then read under that path (M8 batch 8B).
    """

    ref: InputRef
    basis: Basis
    source: Source

    @model_validator(mode="after")
    def _whole_record(self) -> Self:
        reject_workflow_source(self.source)
        if self.ref.kind == "run_output":
            raise ValueError("a record's ref names a record, never a run output")
        if self.ref.path is not None and not (self.ref.kind == "fact" and re.fullmatch(r"/(0|[1-9][0-9]*)", self.ref.path)):
            raise ValueError("a record's ref names the whole record (path null), or one member of a list fact (\"/<index>\")")
        return self


class CapacityThreshold(ContractModel):
    min_pct: CapacityPct
    added_hours: Hours | Literal["not_estimable"]


class WeatherDelay(ContractModel):
    mode: LegMode
    condition_code: Key
    added_hours: Hours


class NetworkElement(_Record):
    """A node or segment, with its optional delay tables (spec §7.6)."""

    element_id: Key
    capacity_delay_table: list[CapacityThreshold] | None
    weather_delay_table: list[WeatherDelay] | None


class CostItem(ContractModel):
    code: Key
    category: CostCategory
    charge_basis: ChargeBasis
    rate: InputValue[Count]  # minor units per charge unit, or basis points for pct_of; may be "unknown"
    currency: CurrencyCode
    pct_of_codes: list[Key]
    condition: NonBlank  # "always" or "when_disruption_active:<element_id>"


class Leg(ContractModel):
    from_node: Key
    to_node: Key
    segment_id: Key
    mode: LegMode
    carrier_id: Key
    tcu_id: Key | None
    travel_hours: InputValue[Hours] | None
    distance_km: InputValue[Count] | None
    planning_speed_kmh: InputValue[Positive] | None
    arrival_handling_hours: InputValue[Hours]
    cost_items: list[CostItem]

    @model_validator(mode="after")
    def _known_values(self) -> Self:
        for name in ("travel_hours", "distance_km", "planning_speed_kmh", "arrival_handling_hours"):
            _known(name, getattr(self, name))
        return self


class RouteProfile(_Record):
    profile_id: Key
    origin_node: Key
    destination_node: Key
    mode_class: ModeClass
    legs: Annotated[list[Leg], Field(min_length=1)]
    currency: CurrencyCode
    change_fee: InputValue[Count]  # minor units; may be "unknown"


class Disruption(_Record):
    disruption_id: Key
    kind: DisruptionKind
    element_id: Key
    start_day: InputValue[Day]
    duration_days: InputValue[Count]  # whole days; may be "unknown"
    capacity_pct: InputValue[CapacityPct] | None  # capacity restrictions only

    @model_validator(mode="after")
    def _check(self) -> Self:
        _known("start_day", self.start_day)
        _known("capacity_pct", self.capacity_pct)
        if (self.kind == DisruptionKind.CAPACITY_RESTRICTION) != (self.capacity_pct is not None):
            raise ValueError("capacity_pct is given exactly for a capacity restriction")
        return self


class WeatherCondition(_Record):
    element_id: Key
    condition_code: Key
    start_day: InputValue[Day]
    duration_days: InputValue[Count]

    @model_validator(mode="after")
    def _check(self) -> Self:
        _known("start_day", self.start_day)
        _known("duration_days", self.duration_days)
        return self


class PackagingProfile(ContractModel):
    units_per_pallet: Positive
    gross_kg_per_pallet: Positive
    pallets_per_container: Positive


class Shipment(ContractModel):
    quantity: InputValue[Count]  # inventory units; may be "unknown" (EC-TTC-19)
    packaging_profile: InputValue[PackagingProfile]  # may be "unknown"


class QuoteWindow(ContractModel):
    valid_from_day: Day
    valid_until_day: Day  # inclusive (P-23)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.valid_until_day < self.valid_from_day:
            raise ValueError("valid_until_day must not precede valid_from_day")
        return self


class Quote(_Record):
    """A user-provided quote (spec §9.6); `profile_id` names its alternative (P-20)."""

    quote_id: Key
    profile_id: Key
    validity: InputValue[QuoteWindow]  # may be "unknown"
    total_amount: InputValue[Money]
    quoted_transit_hours: InputValue[Hours] | None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _known("total_amount", self.total_amount)
        _known("quoted_transit_hours", self.quoted_transit_hours)
        return self


class TtceRequest(ContractModel):
    ready_day: InputValue[Day]
    current_node: InputValue[Key]
    destination_node: InputValue[Key]
    route_profiles: list[RouteProfile]
    current_plan_profile_id: InputValue[Key] | None  # null when the current plan has no route profile
    mode_selection: InputValue[list[ModeClass]]
    excluded_profile_ids: InputValue[list[Key]]
    nodes: list[NetworkElement]
    segments: list[NetworkElement]
    disruptions: list[Disruption]
    weather_conditions: list[WeatherCondition]
    shipment: Shipment  # required with a route plan; its values may be "unknown" (D3, owner decision 2026-11-01)
    quotes: list[Quote]
    analysis_start_date: str | None  # display only; not used by the kernel

    @model_validator(mode="after")
    def _required_known(self) -> Self:
        for name in ("ready_day", "current_node", "destination_node", "current_plan_profile_id", "mode_selection",
                     "excluded_profile_ids"):
            _known(name, getattr(self, name))
        return self
