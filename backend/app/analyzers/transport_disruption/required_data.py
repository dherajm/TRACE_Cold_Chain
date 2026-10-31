"""`transport_disruption` data requests (contracts §3.4 `required_data`; P-18, owner-approved for M8 batch 8B).

Only a route plan needs reference data: the network (route profiles, nodes,
segments, TCUs, carriers, and climate profiles, all of each type, because the
profiles between the plan's origin and destination are only known after
lookup) and the affected shipment (its release and traceability flags, and
its quantity and packaging when no fact gives them, D3). Without a route plan
the scenario's facts are the whole input, so nothing is requested.
"""

from app.models.reference import DataRequest
from app.models.workspace import EffectiveInputs

NETWORK = ("carrier", "climate_profile", "node", "route_profile", "segment", "tcu")


def required_data(inputs: EffectiveInputs) -> list[DataRequest]:
    if inputs.get("current_node") is None:
        return []
    requests = [DataRequest(entity_type=entity, ids=None) for entity in NETWORK]  # type: ignore[arg-type]
    shipment = inputs.get("affected_shipment_id")
    if shipment is not None and isinstance(shipment.value, str):
        requests.append(DataRequest(entity_type="shipment", ids=[shipment.value]))
    return sorted(requests, key=lambda r: r.entity_type)
