"""Private TTCE kernel inputs (spec §7.6, §9.6; contracts §4.3).

These mirror the contract inputs with plain values instead of `InputValue`
wrappers, so the kernel can run before C-10 decides `source` for scenario
inputs. Like the kernel's results, they must not be serialized, persisted, or
passed across a component boundary (Technical Design §5.3). The contract-facing
`estimate_alternatives(TtceRequest) -> TtceResult` waits for C-10.

The literal "unknown" marks an input the spec allows to be unknown (spec §7.6):
a disruption's duration, a cost rate, a change fee, the shipment quantity or
packaging, and a quote's validity.
"""

from dataclasses import dataclass
from typing import Literal

from app.models.common import Basis, ChargeBasis, CostCategory, DisruptionKind, LegMode, ModeClass

Unknown = Literal["unknown"]
UNKNOWN: Unknown = "unknown"
NotEstimable = Literal["not_estimable"]
NOT_ESTIMABLE: NotEstimable = "not_estimable"

ALWAYS = "always"
WHEN_DISRUPTION_ACTIVE = "when_disruption_active:"


@dataclass(frozen=True)
class _CapacityThreshold:
    min_pct: int  # applies when capacity % ≥ min_pct; the highest matching threshold wins
    added_hours: int | NotEstimable


@dataclass(frozen=True)
class _WeatherDelay:
    mode: LegMode
    condition_code: str
    added_hours: int


@dataclass(frozen=True)
class _Element:
    """A node or segment and its optional delay tables (spec §7.6)."""

    element_id: str
    capacity_delay_table: tuple[_CapacityThreshold, ...] | None = None
    weather_delay_table: tuple[_WeatherDelay, ...] | None = None


@dataclass(frozen=True)
class _CostItem:
    code: str
    category: CostCategory
    charge_basis: ChargeBasis
    rate: int | Unknown  # minor units per charge unit; basis points for pct_of
    currency: str
    basis: Basis
    pct_of_codes: tuple[str, ...] = ()
    condition: str = ALWAYS  # or "when_disruption_active:<element_id>"


@dataclass(frozen=True)
class _Leg:
    from_node: str
    to_node: str
    segment_id: str
    mode: LegMode
    arrival_handling_hours: int
    carrier_id: str
    tcu_id: str | None
    travel_hours: int | None = None
    distance_km: int | None = None
    planning_speed_kmh: int | None = None
    cost_items: tuple[_CostItem, ...] = ()


@dataclass(frozen=True)
class _RouteProfile:
    profile_id: str
    origin_node: str
    destination_node: str
    mode_class: ModeClass
    legs: tuple[_Leg, ...]
    currency: str
    change_fee: int | Unknown
    change_fee_basis: Basis


@dataclass(frozen=True)
class _Disruption:
    disruption_id: str
    kind: DisruptionKind
    element_id: str
    start_day: int
    duration_days: int | Unknown
    capacity_pct: int | None = None  # capacity restrictions only


@dataclass(frozen=True)
class _WeatherCondition:
    element_id: str
    start_day: int
    duration_days: int
    condition_code: str


@dataclass(frozen=True)
class _PackagingProfile:
    units_per_pallet: int
    gross_kg_per_pallet: int
    pallets_per_container: int


@dataclass(frozen=True)
class _Shipment:
    quantity: int | Unknown
    packaging_profile: _PackagingProfile | Unknown


@dataclass(frozen=True)
class _Quote:
    quote_id: str
    profile_id: str  # the alternative it applies to (P-20)
    validity: tuple[int, int] | Unknown  # (valid_from_day, valid_until_day), inclusive (P-23)
    total_amount: int
    currency: str
    basis: Basis  # user_provided, or an evidence basis when linked evidence supports it
    quoted_transit_hours: int | None = None


@dataclass(frozen=True)
class _TtceRequest:
    ready_day: int
    current_node: str
    destination_node: str
    route_profiles: tuple[_RouteProfile, ...]  # every profile for this origin and destination
    current_plan_profile_id: str | None
    mode_selection: tuple[ModeClass, ...]  # filtering is on mode_class
    excluded_profile_ids: tuple[str, ...]
    nodes: tuple[_Element, ...]
    segments: tuple[_Element, ...]
    disruptions: tuple[_Disruption, ...]
    weather_conditions: tuple[_WeatherCondition, ...]
    shipment: _Shipment | None
    quotes: tuple[_Quote, ...]
