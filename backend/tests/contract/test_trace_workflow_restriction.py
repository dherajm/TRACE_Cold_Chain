"""`trace_workflow` only on approved workflow-only records (spec §7.1; C-10 decisions D-B to D-D).

Every contract model with a `source` field must either reject `trace_workflow`
(it carries data lineage) or be one of the approved workflow-only records. A
new source-bearing model fails here until it is classified and given an example.
"""

import importlib
import inspect
import pkgutil
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

import app.models
from app.models.common import ContractModel, Source
from app.models.traces import trace_id_for

# Approved by the owner (2026-10-31). Each accepts trace_workflow only when it has no data lineage.
WORKFLOW_ONLY_RECORDS = {"ClarificationQuestion", "DecisionRecord", "AuditEntry"}
IMPLEMENTED_WORKFLOW_ONLY = {"AuditEntry", "DecisionRecord"}  # D6 and M9 (2026-11-01); ClarificationQuestion waits

SI = {"ref": {"kind": "fact", "id": "f-1", "path": None}, "basis": "user_provided", "value": 1, "rule_ids": ["R"]}
TV = {"value": 1, "null_meaning": None, "unit": None, "basis": "user_provided", "source": "user_input",
      "supporting_inputs": [], "unknown_reason": None}

# A valid example of every data-bearing contract model, with source = user_input.
EXAMPLES: dict[str, dict[str, Any]] = {
    "TracedValue": TV,
    "InputValue": {"value": 1, "basis": "user_provided", "source": "user_input", "ref": SI["ref"], "supporting_inputs": [],
                   "assumption_kind": None, "rationale": None, "evidence_ids": []},
    "TraceEntry": {"trace_id": trace_id_for("/o"), "source": "user_input", "output_ref": "/o", "rule_id": "CLK-01",
                   "rule_version": "clock-v1", "inputs": [SI], "intermediate_values": {}},
    "Fact": {"fact_id": "f-1", "name": "opening_inventory", "value": 1, "unit": "inventory_units", "basis": "user_provided",
             "source": "user_input", "evidence_ids": [], "extraction_method": "structured_input", "confirmation": "confirmed",
             "entered_by": "user-1", "entered_at": "2026-10-31T09:00:00Z", "derived_from": [], "supporting_inputs": [],
             "assumption_kind": None, "rationale": None, "mapping_status": "mapped", "superseded_by": None},
    "EvidenceRecord": {"evidence_id": "ev-1", "source_type": "carrier_advisory", "source_reference": "Advisory 12",
                       "locator": None, "locator_unavailable_reason": "printed notice", "published_at": None,
                       "observed_at": None, "retrieved_at": None,
                       "claims": [{"statement": "Closed", "field": None, "value": None, "unit": None}], "excerpt": None,
                       "limitations": "single source", "supersedes": None, "verification_status": "unverified",
                       "verified_by": None, "verified_at": None, "recorded_by": "user-1",
                       "recorded_at": "2026-10-31T09:00:00Z", "source": "user_input"},
    "UnknownInventoryImpact": {"status": "unknown", "reason": "arrival day unknown", "source": "user_input",
                               "supporting_inputs": [SI]},
    "MaterialClaim": {"claim_id": "c-1", "section": 3, "kind": "quantity", "text": "Opening: 1", "value": TV,
                      "basis": "user_provided", "supporting_inputs": [], "source": "user_input",
                      "references": {"fact_ids": ["f-1"], "evidence_ids": [], "quote_ids": [], "trace_ids": []}},
}



def _clock_value(name: str, value: Any = 0, null_meaning: str | None = None) -> dict[str, Any]:
    return {**TV, "value": value, "null_meaning": null_meaning, "basis": "derived", "supporting_inputs": [SI],
            "basis_summary": {"user_provided": 1}, "trace_id": trace_id_for(f"/impact/{name}")}


# An empty horizon (A = 1): every horizon-dependent value is null with empty_horizon.
EXAMPLES["InventoryImpact"] = {
    "horizon": {"first_day": 1, "last_day": None, "empty": True}, "projection": [], "ignored_receipts": [],
    "days_of_cover": _clock_value("days_of_cover", 1),
    **{name: _clock_value(name, None, "empty_horizon") for name in ("breach_day", "stockout_day", "last_fully_covered_day",
                                                                    "min_end_of_day_inventory")},
    "uncovered_days": _clock_value("uncovered_days"), "total_unmet_demand": _clock_value("total_unmet_demand"),
    **{group: {"quantity": _clock_value(f"{group}/quantity"),
               "needed_by_day": _clock_value(f"{group}/needed_by_day", None, "empty_horizon")}
       for group in ("extra_to_avoid_stockout", "extra_to_maintain_safety_stock")},
    "prevents_stockout": True, "maintains_safety_stock": True, "receipt_timing": "start_of_day",
    "clock_conventions_version": "clock-v1", "source": "user_input",
}



def _ttce_examples() -> dict[str, dict[str, Any]]:
    """Real TTCE inputs and outputs from TF-1 V1 (excluding ALT-AIR, to include a not-applicable estimate)."""
    from dataclasses import replace

    from tests.regression.tf1_network import tf1_v1_request
    from tests.unit.engines.ttce.contract_builders import contract_run, lift

    request = lift(replace(tf1_v1_request(), excluded_profile_ids=("ALT-AIR",),
                           weather_conditions=(_weather(),), quotes=(_quote(),)))
    _, _, result = contract_run(request)
    suez = result.alternatives["ALT-SUEZ"]
    assert suez.cost is not None
    return {
        "_Record": {"ref": {"kind": "profile_parameter", "id": "P-1", "path": None}, "basis": "simulated",
                    "source": "user_input"},
        "RouteProfile": request.route_profiles[0].model_dump(mode="json"),
        "NetworkElement": request.nodes[0].model_dump(mode="json"),
        "Disruption": request.disruptions[0].model_dump(mode="json"),
        "WeatherCondition": request.weather_conditions[0].model_dump(mode="json"),
        "Quote": request.quotes[0].model_dump(mode="json"),
        "CostLine": suez.cost.items[0].model_dump(mode="json"),
        "TransportEstimate": result.alternatives["ALT-AIR"].model_dump(mode="json"),
    }


def _weather() -> Any:
    from app.engines.ttce.inputs import _WeatherCondition

    return _WeatherCondition("AIRPORT-O", 1, 2, "severe_storm")


def _quote() -> Any:
    from app.engines.ttce.inputs import _Quote
    from app.models.common import Basis

    return _Quote("Q-RAIL", "ALT-RAIL", (1, 30), 580000, "EUR", Basis.USER_PROVIDED, quoted_transit_hours=504)


EXAMPLES.update(_ttce_examples())


def _planner_examples() -> dict[str, dict[str, Any]]:
    """A real ranked transport candidate from TF-1 V1, through the TTCE and Planner contract paths."""
    from tests.regression.test_tf1_variants import _variant
    from tests.unit.engines.ttce.contract_builders import lift
    from tests.unit.recovery.test_planner_contract import Run

    return {"CandidateEvaluation": Run(lift(_variant("V1"))).result.candidates["ALT-AIR"].model_dump(mode="json")}


EXAMPLES.update(_planner_examples())


def _compliance_examples() -> dict[str, dict[str, Any]]:
    """Real compliance records and a result from TF-1 V1, through the contract pipeline."""
    from tests.regression.tf1_network import tf1_v1_request
    from tests.unit.compliance.contract_builders import Pipeline

    p = Pipeline(tf1_v1_request())
    leg = p.compliance_request.candidates[0].legs[0]
    assert leg.tcu is not None and leg.carrier is not None and leg.arrival_node is not None
    return {"Tcu": leg.tcu.model_dump(mode="json"), "Carrier": leg.carrier.model_dump(mode="json"),
            "Node": leg.arrival_node.model_dump(mode="json"),
            "ComplianceResult": p.compliance["ALT-AIR"].model_dump(mode="json")}


EXAMPLES.update(_compliance_examples())


def _supply_examples() -> dict[str, dict[str, Any]]:
    """A real insulin supply option record (D1)."""
    from tests.regression.supply_pipeline import insulin_option_data, supply_options

    return {"SupplyOption": supply_options(insulin_option_data(), Source.USER_INPUT)[0].model_dump(mode="json")}


EXAMPLES.update(_supply_examples())


def _dataset_examples() -> dict[str, dict[str, Any]]:
    """Real dataset records, as the Simulated Data Adapter builds them (M8 batch 8B)."""
    from app.models.reference import DataRequest
    from tests.regression.dataset_pipeline import adapter

    data = adapter().load([DataRequest(entity_type="climate_profile", ids=None),
                           DataRequest(entity_type="shipment", ids=["SHIP-TF1"])])
    return {"ClimateProfile": data.climate_profiles[0].model_dump(mode="json"),
            "ShipmentRecord": data.shipments[0].model_dump(mode="json")}


EXAMPLES.update(_dataset_examples())


def _run_example() -> dict[str, dict[str, Any]]:
    """A real baseline run of TF-1 through the workspace (M8)."""
    from tests.regression.dataset_pipeline import tf1_facts
    from tests.regression.workspace_session import Session

    s = Session(tf1_facts())
    return {"Run": s.current(s.baseline_id).model_dump(mode="json")}


EXAMPLES.update(_run_example())


def _source_bearing_models() -> dict[str, type[BaseModel]]:
    found = {}
    for info in pkgutil.iter_modules(app.models.__path__, "app.models."):
        module = importlib.import_module(info.name)
        for obj in vars(module).values():
            # A parametrized generic such as TracedValue[Day] is classified with its origin, TracedValue.
            if (inspect.isclass(obj) and issubclass(obj, ContractModel) and obj.__module__ == module.__name__
                    and obj.__pydantic_generic_metadata__["origin"] is None
                    and obj.model_fields.get("source") is not None
                    and obj.model_fields["source"].annotation is Source):
                found[obj.__name__] = obj
    return found


MODELS = _source_bearing_models()


def test_every_source_bearing_model_is_classified() -> None:
    assert set(MODELS) <= set(EXAMPLES) | WORKFLOW_ONLY_RECORDS, set(MODELS) - set(EXAMPLES) - WORKFLOW_ONLY_RECORDS
    assert {"TracedValue", "InputValue", "TraceEntry", "MaterialClaim"} <= set(MODELS)


def test_implemented_workflow_only_records() -> None:
    # Update this set, and add positive and negative cases, when another one is implemented.
    assert set(MODELS) & WORKFLOW_ONLY_RECORDS == IMPLEMENTED_WORKFLOW_ONLY


AUDIT = {"audit_id": 1, "timestamp": "2026-11-01T09:00:00Z", "decision_id": "DEC-1", "actor": "orchestrator",
         "action": "transition", "previous_state": "COMPLIANCE_CHECKED", "new_state": "PENDING_APPROVAL",
         "input_summary": "", "output_summary": "", "rule_set_version": None, "analyzer_id": None,
         "analyzer_version": None, "variant_id": None, "run_id": None, "dossier_version": None,
         "source": "trace_workflow", "authoritative": None, "model_name": None}


def test_audit_entry_accepts_trace_workflow_for_a_pure_state_transition() -> None:
    assert MODELS["AuditEntry"].model_validate(AUDIT).source == Source.TRACE_WORKFLOW


def test_audit_entry_rejects_trace_workflow_without_a_state_transition() -> None:
    with pytest.raises(ValidationError, match="trace_workflow"):
        MODELS["AuditEntry"].model_validate({**AUDIT, "previous_state": None, "new_state": None, "action": "login"})


@pytest.mark.parametrize("source", ["user_input", "simulated"])
def test_audit_entry_summarizing_a_record_keeps_its_source(source: str) -> None:
    data = {**AUDIT, "source": source, "previous_state": None, "new_state": None, "action": "edit_variant"}
    assert MODELS["AuditEntry"].model_validate(data).source == source


# Records whose source is checked against what their content propagates (M8: a run's source is its outputs').
CONTENT_SOURCED = {"Run"}


def test_content_sourced_records_refuse_a_source_their_content_does_not_propagate() -> None:
    for name in CONTENT_SOURCED:
        given = EXAMPLES[name]["source"]
        other = Source.USER_INPUT if given == Source.SIMULATED.value else Source.SIMULATED
        assert MODELS[name].model_validate(EXAMPLES[name]).source == given
        with pytest.raises(ValidationError, match="propagated"):
            MODELS[name].model_validate({**EXAMPLES[name], "source": other})


@pytest.mark.parametrize("name", sorted(set(EXAMPLES) - CONTENT_SOURCED))
def test_data_bearing_model_accepts_data_sources(name: str) -> None:
    for source in (Source.USER_INPUT, Source.SIMULATED):
        data = {**EXAMPLES[name], "source": source}
        if name == "MaterialClaim":
            data["value"] = {**TV, "source": source}
        if name == "EvidenceRecord" and source == Source.SIMULATED:
            data["verification_status"] = "simulated"  # established: simulated evidence is never verified
        assert MODELS[name].model_validate(data).source == source


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_data_bearing_model_rejects_trace_workflow(name: str) -> None:
    data = {**EXAMPLES[name], "source": "trace_workflow"}
    with pytest.raises(ValidationError, match="trace_workflow"):
        MODELS[name].model_validate(data)


DECISION = {"decision_id": "scn-1", "state": "RECEIVED", "analyzer": None, "workspace_id": None,
            "decision_variant_id": None, "current_run_id": None, "current_dossier_version": None,
            "recommended_candidate_id": None, "source": "trace_workflow", "approval": None, "rejection": None,
            "execution": None, "withdrawal": None}


def test_the_decision_record_is_trace_workflow_only() -> None:  # D-C: no data lineage of its own
    assert MODELS["DecisionRecord"].model_validate(DECISION).source == Source.TRACE_WORKFLOW
    for source in ("user_input", "simulated"):
        with pytest.raises(ValidationError, match="trace_workflow"):
            MODELS["DecisionRecord"].model_validate({**DECISION, "source": source})
