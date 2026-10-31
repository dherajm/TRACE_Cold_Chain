"""Reference data and data requests (AGENT_CONTRACTS.md §3.4; architecture ARCH-07; spec §7.6).

An analyzer declares the dataset records it needs (`required_data`); the
orchestrator has the data adapter load them and passes `ReferenceData` to the
analyzer's `run`. The analyzer never reads files.

`DataRequest` is P-18 (Technical Design default, owner-approved for M8 batch
8B): an entity type and the IDs wanted, where `ids = None` asks for every
record of that type (an analyzer cannot know route-profile IDs before lookup).

Each record carries one record-level `ref` (`profile_parameter`, its own ID),
`basis`, and `source`, and its plain fields are read by path, the pattern of
the TTCE records (batch 7B-4; owner decision for 8B). Simulated records have
basis and source `simulated` (contracts §1.6 item 5).
"""

from typing import Literal, Self

from pydantic import model_validator

from app.models.common import ContractModel, Day, Key, TemperatureC
from app.models.compliance import Carrier, Node, Tcu
from app.models.ttce_request import Count, NetworkElement, PackagingProfile, RouteProfile, _Record

EntityType = Literal["route_profile", "node", "segment", "tcu", "carrier", "climate_profile", "shipment"]


class DataRequest(ContractModel):
    entity_type: EntityType
    ids: list[Key] | None  # None: every record of this type


class ClimateProfile(_Record):
    """Expected ambient for an element in a season (spec §7.6); read by GDP-TEMP-04."""

    season: Key
    element_id: Key
    min_c: TemperatureC
    max_c: TemperatureC


class ShipmentRecord(_Record):
    """The affected shipment (spec §7.6 Shipment); GDP-STATUS-01 and GDP-TRACE-01 read its flags."""

    shipment_id: Key
    quantity: Count
    packaging_profile: PackagingProfile
    current_node: Key
    ready_day: Day
    released: bool
    batch_traceable: bool


class ReferenceData(ContractModel):
    dataset_version: Key
    route_profiles: list[RouteProfile]
    nodes: list[NetworkElement]  # delay tables (TTCE)
    node_authorizations: list[Node]  # GDP authorization (Compliance)
    segments: list[NetworkElement]
    tcus: list[Tcu]
    carriers: list[Carrier]
    climate_profiles: list[ClimateProfile]
    shipments: list[ShipmentRecord]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        keyed = {
            "route_profiles": [r.profile_id for r in self.route_profiles],
            "nodes": [n.element_id for n in self.nodes],
            "node_authorizations": [n.node_id for n in self.node_authorizations],
            "segments": [s.element_id for s in self.segments],
            "tcus": [t.tcu_id for t in self.tcus],
            "carriers": [c.carrier_id for c in self.carriers],
            "climate_profiles": [f"{c.season}/{c.element_id}" for c in self.climate_profiles],
            "shipments": [s.shipment_id for s in self.shipments],
        }
        for name, ids in keyed.items():
            if len(ids) != len(set(ids)):
                raise ValueError(f"{name} have duplicate IDs")
        return self
