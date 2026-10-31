"""An orchestrator over an in-memory database, the real dataset and registry, and test-only demo users.

The demo passwords here are throwaway test values for this in-memory harness,
never real credentials; production reads them from the environment only.
"""

import copy
import itertools
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.adapters.simulated import SimulatedDataAdapter
from app.auth.sessions import SessionStore
from app.auth.users import load_users, password_variable
from app.interpreter.keywords import _parse_keyword_table
from app.models.compliance import RulePackConfig
from app.orchestrator.orchestrator import DecisionOrchestrator
from app.orchestrator.persistence.database import Database
from app.router.registry import _build_production_registry
from tests.regression.supply_pipeline import insulin_option_data

APP = Path(__file__).resolve().parents[2] / "app"
TEST_PASSWORDS = {"approver-1": "test-approver-pass", "planner-1": "test-planner-pass"}
ENV = {"TRACE_DEMO_USERS": "approver-1:approver,planner-1:planner",
       **{password_variable(user): password for user, password in TEST_PASSWORDS.items()}}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def make() -> tuple[DecisionOrchestrator, Clock]:
    counter = itertools.count(1)
    clock = Clock()
    orchestrator = DecisionOrchestrator(
        db=Database(":memory:"), adapter=SimulatedDataAdapter(APP / "data" / "simulated" / "sim-network-v1"),
        registry=_build_production_registry(),
        rule_pack=RulePackConfig.model_validate(json.loads((APP / "compliance" / "rule_packs" / "gdp_cold_chain_demo_v2.json").read_text())),
        keyword_table=_parse_keyword_table(json.loads((APP / "interpreter" / "config" / "keyword_table_v1.json").read_text())),
        users=load_users(ENV), sessions=SessionStore(), clock=clock, ids=lambda: f"id-{next(counter)}")
    return orchestrator, clock


def login(orchestrator: DecisionOrchestrator, user: str) -> str:
    return orchestrator.login(user, TEST_PASSWORDS[user])[0]


def fact(value: Any, unit: str | None = None) -> dict[str, Any]:
    return {"value": value, "unit": unit}


def insulin_input(scenario_id: str = "scn-insulin", shipment: str = "SHIP-INS-1", **changes: Any) -> dict[str, Any]:
    facts = {
        "product_id": fact("INSULIN"), "regulatory_profile": fact("gdp_cold_chain"), "affected_shipment_id": fact(shipment),
        "opening_inventory": fact(4200, "inventory_units"), "daily_demand": fact(420, "inventory_units_per_day"),
        "safety_stock": fact(840, "inventory_units"), "scheduled_receipts": fact([], "inventory_units"),
        "new_arrival_day": fact(12, "day"), "candidate_options": fact(copy.deepcopy(insulin_option_data())),
    }
    facts.update(changes)
    return {"scenario_id": scenario_id, "declared_type": "transport_disruption", "declared_subtype": "shipment_delay",
            "structured_facts": {k: v for k, v in facts.items() if v is not None}}


def tf1_input(scenario_id: str = "scn-tf1", shipment: str = "SHIP-TF1", **changes: Any) -> dict[str, Any]:
    facts = {
        "product_id": fact("P-1"), "regulatory_profile": fact("gdp_cold_chain"), "affected_shipment_id": fact(shipment),
        "current_node": fact("ORIGIN"), "destination_node": fact("DEST"), "ready_day": fact(1, "day"),
        "current_route_profile_id": fact("ALT-SUEZ"), "opening_inventory": fact(6000, "inventory_units"),
        "daily_demand": fact(500, "inventory_units_per_day"), "safety_stock": fact(1000, "inventory_units"),
        "scheduled_receipts": fact([], "inventory_units"), "season": fact("spring_autumn"),
        "disruptions": fact([{"disruption_id": "DIS-RED-SEA", "kind": "closure", "element_id": "SEG-RED-SEA",
                              "start_day": 1, "duration_days": 14}]),
        "temperature_excursions": fact([]),
        "shipment_quantity": fact(5000, "inventory_units"),  # D3: required with a route plan
        "packaging_profile": fact({"units_per_pallet": 500, "gross_kg_per_pallet": 250, "pallets_per_container": 20}),
    }
    facts.update(changes)
    return {"scenario_id": scenario_id, "declared_type": "transport_disruption", "declared_subtype": "route_disruption",
            "structured_facts": {k: v for k, v in facts.items() if v is not None}}
