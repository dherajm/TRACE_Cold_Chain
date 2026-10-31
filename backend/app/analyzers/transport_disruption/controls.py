"""`transport_disruption` control catalog (spec §10.9; contracts §3.3, §3.4 `control_catalog`; FR-WS-11, FR-WS-12; AC-42).

Each control declares the inputs it sets (P-32: input names) and its dependent
outputs as rule IDs (D-1: expanded per run downstream). A control is enabled
only if a model rule consumes it in this scenario, otherwise it is disabled
with the reason (no decorative controls):

- without a route plan, transport controls are disabled ("no route plan in
  this scenario", EC-WS-12) and the direct current-plan arrival is enabled;
  with one, the direct arrival is disabled (it would conflict, EC-SEN-15);
- capacity restrictions are enabled per element with a capacity-delay table,
  weather per element with a weather-delay table (FR-TTC-05, AC-35, AC-36);
- tariff is deferred and exchange rates unsupported (FR-WS-11).
"""

from app.models.reference import ReferenceData
from app.models.routing import ControlDefinition, EvaluatedControl
from app.models.workspace import EffectiveInputs

NO_ROUTE_PLAN = "no route plan in this scenario"
CLOCK = [f"CLK-0{i}" for i in range(1, 9)]
RANKING = [f"REC-RANK-0{i}" for i in range(1, 8)] + ["REC-SELECT-01"]


def _control(control_id: str, label: str, sets: list[str], dependent: list[str], status: str = "supported",
             status_label: str | None = None) -> ControlDefinition:
    return ControlDefinition(control_id=control_id, label=label, sets=sets, dependent_outputs=dependent,
                             mvp_status=status, status_label=status_label)  # type: ignore[arg-type]


CATALOG: tuple[ControlDefinition, ...] = (
    _control("origin_destination", "Origin and destination", ["current_node", "destination_node"], ["TT-08", "TT-09"]),
    _control("route_selection", "Route selection", ["excluded_profile_ids", "current_route_profile_id"],
             ["TT-09", "REC-RANK-07", "REC-SELECT-01"]),
    _control("transport_modes", "Transport modes", ["mode_selection"], ["TT-09", "REC-RANK-07"]),
    _control("ready_day", "Ready day", ["ready_day"], ["TT-07", "TT-08", "TT-09"]),
    _control("current_plan_arrival", "Current-plan arrival (direct)",
             ["new_arrival_day", "original_arrival_day", "delay_days"], ["SEN-DER-01", *CLOCK]),
    _control("closure", "Disruption: closure", ["disruptions"], ["TT-01", "TT-05", "TC-03", "GDP-TRANSIT-01"]),
    _control("capacity_restriction", "Capacity restriction", ["disruptions"], ["TT-02", "TT-06"]),
    _control("weather", "Weather condition", ["weather_conditions"], ["TT-03"]),
    _control("season_ambient", "Season and ambient temperature", ["season", "ambient_overrides"], ["GDP-TEMP-04"]),
    _control("temperature_excursion", "Product temperature excursion", ["temperature_excursions"],
             ["GDP-TEMP-02", "GDP-TEMP-04"]),
    _control("inventory", "Inventory", ["opening_inventory", "safety_stock", "scheduled_receipts"], CLOCK),
    _control("demand", "Demand", ["daily_demand"], CLOCK),
    _control("shipment", "Shipment quantity and packaging", ["shipment_quantity", "packaging_profile"], ["TC-01"]),
    _control("supply_options", "Supply options", ["candidate_options"], RANKING),
    _control("rates", "Rates, surcharges, change fees", ["rate_overrides"], ["TC-02", "TC-03", "TC-04", "TC-05"]),
    _control("quotes", "Carrier quotes", ["quotes"], ["TQ-01", "TQ-02", "TQ-03"]),
    _control("tariff", "Tariff or duty rate", ["tariff_rates"], [], "deferred",
             "Deferred: tariff analyzer not implemented"),
    _control("exchange_rates", "Exchange rates", ["exchange_rates"], [], "unsupported",
             "Unsupported in MVP: currency conversion"),
)

TRANSPORT = {"origin_destination", "route_selection", "transport_modes", "ready_day", "closure", "capacity_restriction",
             "weather", "season_ambient", "temperature_excursion", "shipment", "rates", "quotes"}


def control_catalog(inputs: EffectiveInputs, data: ReferenceData) -> list[EvaluatedControl]:
    """Every catalog control, enabled or disabled with its reason for this scenario (FR-WS-12)."""
    route_plan = inputs.get("current_node") is not None
    elements = [*data.nodes, *data.segments]
    capacity = {e.element_id: e.capacity_delay_table is not None for e in elements}
    weather = {e.element_id: e.weather_delay_table is not None for e in elements}
    evaluated = []
    for control in CATALOG:
        scope: dict[str, bool] | None = None
        reason: str | None = None
        if control.mvp_status != "supported":
            reason = control.status_label
        elif control.control_id in TRANSPORT and not route_plan:
            reason = NO_ROUTE_PLAN
        elif control.control_id == "current_plan_arrival" and route_plan:
            reason = "the current plan is a route profile; its arrival comes from the TTCE"
        elif control.control_id == "capacity_restriction":
            scope = capacity
            reason = None if any(capacity.values()) else "no element has a capacity-delay table"
        elif control.control_id == "weather":
            scope = weather
            reason = None if any(weather.values()) else "no element has a weather-delay table"
        evaluated.append(EvaluatedControl(**control.model_dump(), enabled=reason is None, disabled_reason=reason,
                                          element_scope=scope))
    return evaluated
