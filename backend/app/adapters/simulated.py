"""Simulated Data Adapter (architecture ARCH-07, ADR-10; Technical Design §3.14; contracts §3.4).

Loads `app/data/simulated/<dataset>/` once: the manifest, then each entity file,
validated against `app.models.network`. A missing or invalid file raises
`DatasetInvalid`, which stops start-up (fail closed). Read-only.

Every record is stamped `basis = "simulated"`, `source = "simulated"`, with a
`profile_parameter` reference to its own ID (contracts §1.6 item 5); a value
inside a record is referenced by path into it (P-07). `load` answers data
requests (P-18) deterministically: records in dataset order, IDs not in the
dataset are an error rather than a silent gap.
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.models.common import Basis, Source
from app.models.compliance import Carrier, Node, Tcu
from app.models.network import (
    CarrierFile,
    ClimateProfileFile,
    DatasetManifest,
    NodeFile,
    RouteProfileFile,
    SegmentFile,
    ShipmentFile,
    TcuFile,
)
from app.models.reference import ClimateProfile, DataRequest, ReferenceData, ShipmentRecord
from app.models.ttce_request import NetworkElement, RouteProfile

SIMULATED = {"basis": Basis.SIMULATED.value, "source": Source.SIMULATED.value}


class DatasetInvalid(RuntimeError):
    """A dataset file is missing or invalid; start-up stops (Technical Design §3.14)."""


class UnknownRecord(ValueError):
    """A data request names a record the dataset does not have."""


def _record(ref_id: str) -> dict[str, Any]:
    return {"ref": {"kind": "profile_parameter", "id": ref_id, "path": None}, **SIMULATED}


def _value(value: Any, ref_id: str, path: str) -> dict[str, Any]:
    return {"value": value, **SIMULATED, "ref": {"kind": "profile_parameter", "id": ref_id, "path": path},
            "supporting_inputs": [], "assumption_kind": None, "rationale": None, "evidence_ids": []}


def _profile(p: RouteProfileFile) -> RouteProfile:
    pid = p.profile_id

    def leg_value(index: int, name: str, value: Any) -> dict[str, Any] | None:
        return None if value is None else _value(value, pid, f"/legs/{index}/{name}")

    legs = [{
        "from_node": leg.from_node, "to_node": leg.to_node, "segment_id": leg.segment_id, "mode": leg.mode.value,
        "carrier_id": leg.carrier_id, "tcu_id": leg.tcu_id,
        "travel_hours": leg_value(i, "travel_hours", leg.travel_hours),
        "distance_km": leg_value(i, "distance_km", leg.distance_km),
        "planning_speed_kmh": leg_value(i, "planning_speed_kmh", leg.planning_speed_kmh),
        "arrival_handling_hours": leg_value(i, "arrival_handling_hours", leg.arrival_handling_hours),
        "cost_items": [{"code": c.code, "category": c.category.value, "charge_basis": c.charge_basis.value,
                        "rate": _value(c.rate, pid, f"/legs/{i}/cost_items/{j}/rate"), "currency": c.currency,
                        "pct_of_codes": list(c.pct_of_codes), "condition": c.condition}
                       for j, c in enumerate(leg.cost_items)],
    } for i, leg in enumerate(p.legs)]
    return RouteProfile.model_validate({
        **_record(pid), "profile_id": pid, "origin_node": p.origin_node, "destination_node": p.destination_node,
        "mode_class": p.mode_class.value, "legs": legs, "currency": p.currency,
        "change_fee": _value(p.change_fee, pid, "/change_fee")})


def _element(element_id: str, raw: NodeFile | SegmentFile) -> NetworkElement:
    dump = raw.model_dump(mode="json")
    return NetworkElement.model_validate({**_record(element_id), "element_id": element_id,
                                          "capacity_delay_table": dump["capacity_delay_table"],
                                          "weather_delay_table": dump["weather_delay_table"]})


def climate_ref_id(season: str, element_id: str) -> str:
    return f"climate:{season}:{element_id}"


class SimulatedDataAdapter:
    name = "simulated"

    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir
        try:
            manifest = DatasetManifest.model_validate(self._read("manifest.json"))
            files = manifest.files
            nodes = [NodeFile.model_validate(r) for r in self._read(files.nodes)]
            segments = [SegmentFile.model_validate(r) for r in self._read(files.segments)]
            profiles = [RouteProfileFile.model_validate(r) for r in self._read(files.route_profiles)]
            tcus = [TcuFile.model_validate(r) for r in self._read(files.tcus)]
            carriers = [CarrierFile.model_validate(r) for r in self._read(files.carriers)]
            climate = [ClimateProfileFile.model_validate(r) for r in self._read(files.climate_profiles)]
            shipments = [ShipmentFile.model_validate(r) for r in self._read(files.shipments)]
            self._data = ReferenceData(
                dataset_version=manifest.dataset_version,
                route_profiles=[_profile(p) for p in profiles],
                nodes=[_element(n.node_id, n) for n in nodes],
                node_authorizations=[Node.model_validate({**_record(n.node_id), "node_id": n.node_id,
                                                          "gdp_authorized": n.gdp_authorized}) for n in nodes],
                segments=[_element(s.segment_id, s) for s in segments],
                tcus=[Tcu.model_validate({**_record(t.tcu_id), **t.model_dump(mode="json", exclude={"type"})})
                      for t in tcus],
                carriers=[Carrier.model_validate({**_record(c.carrier_id), **c.model_dump(mode="json")}) for c in carriers],
                climate_profiles=[ClimateProfile.model_validate({**_record(climate_ref_id(c.season, c.element_id)),
                                                                 **c.model_dump(mode="json")}) for c in climate],
                shipments=[ShipmentRecord.model_validate({**_record(s.shipment_id), **s.model_dump(mode="json")})
                           for s in shipments],
            )
        except (OSError, ValueError, ValidationError) as exc:
            raise DatasetInvalid(f"dataset {data_dir} is missing or invalid: {exc}") from exc

    def _read(self, name: str) -> Any:
        return json.loads((self._dir / name).read_text(encoding="utf-8"))

    def dataset_version(self) -> str:
        return self._data.dataset_version

    def load(self, requests: Sequence[DataRequest]) -> ReferenceData:
        """The requested records; a type not requested is empty. An unknown ID raises `UnknownRecord`."""
        data = self._data
        pools: dict[str, tuple[str, list[Any], Any]] = {
            "route_profile": ("route_profiles", data.route_profiles, lambda r: r.profile_id),
            "segment": ("segments", data.segments, lambda r: r.element_id),
            "tcu": ("tcus", data.tcus, lambda r: r.tcu_id),
            "carrier": ("carriers", data.carriers, lambda r: r.carrier_id),
            "climate_profile": ("climate_profiles", data.climate_profiles, lambda r: f"{r.season}/{r.element_id}"),
            "shipment": ("shipments", data.shipments, lambda r: r.shipment_id),
        }
        wanted: dict[str, set[str] | None] = {}
        for request in requests:
            if request.entity_type in wanted and wanted[request.entity_type] is None:
                continue
            ids = None if request.ids is None else set(request.ids) | (wanted.get(request.entity_type) or set())
            wanted[request.entity_type] = ids

        def pick(entity: str, records: list[Any], key: Any) -> list[Any]:
            if entity not in wanted:
                return []
            ids = wanted[entity]
            if ids is None:
                return list(records)
            missing = ids - {key(r) for r in records}
            if missing:
                raise UnknownRecord(f"the dataset has no {entity} {sorted(missing)}")
            return [r for r in records if key(r) in ids]

        picked = {field: pick(entity, records, key) for entity, (field, records, key) in pools.items()}
        nodes = pick("node", data.nodes, lambda r: r.element_id)
        authorizations = [a for a in data.node_authorizations if a.node_id in {n.element_id for n in nodes}]
        return ReferenceData(dataset_version=data.dataset_version, nodes=nodes, node_authorizations=authorizations,
                             **picked)
