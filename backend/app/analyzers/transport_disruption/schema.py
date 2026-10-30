"""Input schema of the `transport_disruption` analyzer (spec §10.4; FR-TRN-01, FR-TRN-02).

Every input accepts the bases `user_provided`, `verified_evidence`,
`unverified_evidence`, `assumption`, `simulated`, and `derived`. Event inputs
(disruptions, weather, excursions, ambient overrides) are typed `json` here;
their structure is checked when the analyzer builds its run inputs (M8).

`regulatory_profile` is typed `string`, not an enum: an unsupported profile
(e.g. `hazmat`) must reach routing and give coverage unavailable (EC-RTE-07)
rather than a 422 at intake.

`cost_currency` is required when a user-entered cost exists (spec §10.4);
that conditional check needs the quotes and options, so it is enforced with
the run inputs (M8).
"""

from app.models.common import Basis
from app.models.routing import InputSchemaField

ANALYZER_ID = "transport_disruption"
ANALYZER_VERSION = "transport_disruption-v1"  # P-08, Technical Design default

ACCEPTED_BASES = [
    Basis.USER_PROVIDED, Basis.VERIFIED_EVIDENCE, Basis.UNVERIFIED_EVIDENCE,
    Basis.ASSUMPTION, Basis.SIMULATED, Basis.DERIVED,
]

DIRECT = "current_plan_arrival/direct"
ROUTE_PLAN = "current_plan_arrival/route_plan"


def _field(
    name: str,
    type_: str,
    unit: str | None = None,
    *,
    required: bool = False,
    group: str | None = None,
    derivation: str | None = None,
    allows_unknown: bool = False,
) -> InputSchemaField:
    return InputSchemaField(
        name=name, type=type_, unit=unit, required=required, required_group=group,
        accepted_bases=ACCEPTED_BASES, derivation=derivation, allows_unknown=allows_unknown,
    )


INPUT_SCHEMA: tuple[InputSchemaField, ...] = (
    _field("product_id", "string", required=True),
    _field("regulatory_profile", "string", required=True),
    _field("affected_shipment_id", "string", required=True),
    # Current-plan arrival: a direct or derived day, or a route plan (FR-TRN-03).
    _field("new_arrival_day", "day", "day", group=DIRECT, derivation="original_arrival_day + delay_days"),
    _field("current_node", "string", group=ROUTE_PLAN),
    _field("destination_node", "string", group=ROUTE_PLAN),
    _field("ready_day", "day", "day", group=ROUTE_PLAN),
    _field("current_route_profile_id", "string", group=ROUTE_PLAN),
    _field("original_arrival_day", "day", "day"),
    _field("delay_days", "integer", "days"),  # never defaulted
    _field("opening_inventory", "inventory_units", "inventory_units", required=True),
    _field("daily_demand", "inventory_units", "inventory_units_per_day", required=True),
    _field("safety_stock", "inventory_units", "inventory_units", required=True),
    _field("scheduled_receipts", "receipts", "inventory_units", required=True),  # may be an explicit empty list
    _field("shipment_quantity", "inventory_units", "inventory_units"),
    _field("packaging_profile", "packaging_profile"),
    _field("mode_selection", "mode_selection"),
    _field("disruptions", "json", allows_unknown=True),
    _field("weather_conditions", "json"),
    _field("temperature_excursions", "json"),
    _field("season", "string"),
    _field("ambient_overrides", "json"),
    _field("cost_currency", "currency"),
    _field("analysis_start_date", "date"),
)
