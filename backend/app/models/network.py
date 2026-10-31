"""Simulated dataset file models (spec §7.6; architecture ADR-10; Technical Design §3.14).

The files under `app/data/simulated/<dataset_id>/` are JSON with a version
manifest (ADR-10). Each file is validated against these models when loaded;
any error stops start-up. The models hold plain values only: the adapter
stamps every record with `basis = "simulated"`, `source = "simulated"`, and a
`profile_parameter` reference when it builds `ReferenceData` (contracts §3.4).
Optional spec §7.6 fields the dataset does not give (node labels and types) are
absent rather than invented.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from app.models.common import (
    ChargeBasis,
    ContractModel,
    CostCategory,
    CurrencyCode,
    Day,
    Hours,
    Key,
    LegMode,
    ModeClass,
    NodeType,
    TcuType,
    TemperatureC,
)
from app.models.ttce_request import CapacityThreshold, Count, PackagingProfile, Positive, WeatherDelay


class DatasetFiles(ContractModel):
    nodes: Key
    segments: Key
    route_profiles: Key
    tcus: Key
    carriers: Key
    climate_profiles: Key
    shipments: Key


class DatasetManifest(ContractModel):
    dataset_id: Key
    dataset_version: Key  # recorded as VersionSet.dataset_version (P-08)
    description: str
    files: DatasetFiles


class NodeFile(ContractModel):
    node_id: Key
    label: str | None = None
    node_type: NodeType | None = None
    gdp_authorized: bool
    capacity_delay_table: list[CapacityThreshold] | None = None
    weather_delay_table: list[WeatherDelay] | None = None


class SegmentFile(ContractModel):
    segment_id: Key
    label: str | None = None
    capacity_delay_table: list[CapacityThreshold] | None = None
    weather_delay_table: list[WeatherDelay] | None = None


class CostItemFile(ContractModel):
    code: Key
    category: CostCategory
    charge_basis: ChargeBasis
    rate: Count | Literal["unknown"]
    currency: CurrencyCode
    pct_of_codes: list[Key] = []
    condition: Annotated[str, Field(min_length=1)] = "always"


class LegFile(ContractModel):
    from_node: Key
    to_node: Key
    segment_id: Key
    mode: LegMode
    carrier_id: Key
    tcu_id: Key | None
    travel_hours: Hours | None = None
    distance_km: Count | None = None
    planning_speed_kmh: Positive | None = None
    arrival_handling_hours: Hours
    cost_items: list[CostItemFile]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.travel_hours is None) == (self.distance_km is None or self.planning_speed_kmh is None):
            raise ValueError("a leg gives travel_hours, or distance_km with planning_speed_kmh (spec §7.6)")
        return self


class RouteProfileFile(ContractModel):
    profile_id: Key
    origin_node: Key
    destination_node: Key
    mode_class: ModeClass
    currency: CurrencyCode
    change_fee: Count | Literal["unknown"]
    legs: Annotated[list[LegFile], Field(min_length=1)]


class TcuFile(ContractModel):
    tcu_id: Key
    type: TcuType
    product_min_c: TemperatureC
    product_max_c: TemperatureC
    ambient_min_c: TemperatureC
    ambient_max_c: TemperatureC
    validated_duration_hours: Hours
    monitoring: bool


class CarrierFile(ContractModel):
    carrier_id: Key
    qualified: bool  # the dataset flag (C-03)


class ShipmentFile(ContractModel):
    shipment_id: Key
    quantity: Count
    packaging_profile: PackagingProfile
    current_node: Key
    ready_day: Day
    released: bool
    batch_traceable: bool


class ClimateProfileFile(ContractModel):
    season: Key
    element_id: Key
    min_c: TemperatureC
    max_c: TemperatureC

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min_c > self.max_c:
            raise ValueError("a climate profile's minimum is above its maximum")
        return self
