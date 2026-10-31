"""M8 batch 8B: the simulated dataset, the data adapter, `required_data`, `EffectiveInputs`, and `run(inputs, data)`.

The scenario is entered as facts only; everything else comes from
`sim-network-v1`. TF-1 V1 must reproduce its golden values (spec §11.2), and the
insulin fixture (spec §11.1) and AC-19 run through the same entry point.
"""

import copy
import json
import shutil
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from app.adapters.simulated import DatasetInvalid, SimulatedDataAdapter, UnknownRecord
from app.analyzers.transport_disruption.inputs import RunInputsInvalid
from app.analyzers.transport_disruption.required_data import required_data
from app.models.common import Basis, Source
from app.models.output_layout import alternative
from app.models.reference import DataRequest
from app.models.workspace import EffectiveInputs, effective_inputs
from app.traces.positions import validate_run_trace
from tests.regression.dataset_pipeline import DATASET, RED_SEA, DatasetPipeline, adapter, tf1_facts
from tests.regression.supply_pipeline import insulin_option_data
from tests.unit.dossier.contract_builders import DossierRun, fact
from tests.unit.interpreter.derived_builders import derived_facts

ALL = [DataRequest(entity_type=t, ids=None) for t in  # type: ignore[arg-type]
       ("carrier", "climate_profile", "node", "route_profile", "segment", "shipment", "tcu")]


@cache
def v1() -> DatasetPipeline:
    return DatasetPipeline(tf1_facts())


# --- Dataset and adapter (ADR-10, Technical Design §3.14) ------------------------------------------------------------


def test_the_dataset_loads_with_its_version_and_every_record_is_simulated() -> None:
    data = adapter().load(ALL)
    assert data.dataset_version == "sim-network-v1" == adapter().dataset_version()
    assert (len(data.route_profiles), len(data.nodes), len(data.segments), len(data.tcus), len(data.carriers),
            len(data.climate_profiles), len(data.shipments)) == (5, 10, 13, 5, 4, 13, 1)
    records = [*data.route_profiles, *data.nodes, *data.node_authorizations, *data.segments, *data.tcus,
               *data.carriers, *data.climate_profiles, *data.shipments]
    assert all((r.basis, r.source, r.ref.kind) == (Basis.SIMULATED, Source.SIMULATED, "profile_parameter") for r in records)


def test_loading_is_deterministic_and_filters_by_id() -> None:
    assert adapter().load(ALL) == SimulatedDataAdapter(DATASET).load(ALL)
    picked = adapter().load([DataRequest(entity_type="tcu", ids=["TCU-REEFER-1"])])
    assert [t.tcu_id for t in picked.tcus] == ["TCU-REEFER-1"] and picked.route_profiles == []
    with pytest.raises(UnknownRecord):
        adapter().load([DataRequest(entity_type="carrier", ids=["CAR-NOWHERE"])])


@pytest.mark.parametrize("damage", ["missing", "invalid"])
def test_a_missing_or_invalid_file_stops_loading(tmp_path: Path, damage: str) -> None:
    copy_dir = tmp_path / "sim-network-v1"
    shutil.copytree(DATASET, copy_dir)
    if damage == "missing":
        (copy_dir / "tcus.json").unlink()
    else:
        tcus = json.loads((copy_dir / "tcus.json").read_text())
        tcus[0]["validated_duration_hours"] = -1
        (copy_dir / "tcus.json").write_text(json.dumps(tcus))
    with pytest.raises(DatasetInvalid):
        SimulatedDataAdapter(copy_dir)


# --- required_data (P-18) and EffectiveInputs -------------------------------------------------------------------------


def test_required_data_asks_for_the_shipment_and_with_a_route_plan_the_network() -> None:
    with_plan = required_data(v1().inputs)
    assert [(r.entity_type, r.ids) for r in with_plan] == [
        ("carrier", None), ("climate_profile", None), ("node", None), ("route_profile", None), ("segment", None),
        ("shipment", ["SHIP-TF1"]), ("tcu", None)]
    no_plan = effective_inputs(tf1_facts(current_node=None, destination_node=None, ready_day=None,
                                         current_route_profile_id=None))
    assert required_data(no_plan) == []  # the facts are the whole input


def test_effective_inputs_hold_one_usable_fact_per_input() -> None:
    facts = tf1_facts()
    proposed = fact("f-proposed", "season", "winter", None, confirmation="proposed")
    superseded = fact("f-old", "ready_day", 3, "day", superseded_by="f-ready_day")
    inputs = effective_inputs([*facts, proposed, superseded], ["cost_currency"])
    assert [f.fact_id for f in inputs.facts] == sorted(f.fact_id for f in facts)
    assert inputs.unknown_inputs == ["cost_currency"]
    with pytest.raises(ValueError, match="resolve the conflict"):
        effective_inputs([*facts, fact("f-other", "season", "winter", None)])
    with pytest.raises(ValueError):
        EffectiveInputs(facts=[proposed], unknown_inputs=[])


# --- TF-1 V1 from facts and the dataset ------------------------------------------------------------------------------


def test_tf1_v1_golden_values_from_the_dataset() -> None:
    p = v1()
    assert {cid: c.rank for cid, c in p.planner.candidates.items()} == {
        "ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": 5}
    arrivals = {pid: (e.arrival_day.value, e.cost.total.value.amount_minor)  # type: ignore[union-attr]
                for pid, e in p.ttce.alternatives.items()}  # type: ignore[union-attr]
    assert arrivals == {"ALT-AIR": (5, 1367500), "ALT-SEAAIR": (19, 1060000), "ALT-RAIL": (24, 640000),
                        "ALT-CAPE": (37, 516000), "ALT-SUEZ": (38, 450000)}
    assert p.recommended == "ALT-AIR" and p.failing() == {cid: set() for cid in p.planner.candidates}
    assert p.baseline_impact.stockout_day.value == 13  # type: ignore[union-attr]
    assert validate_run_trace(p.document(), p.trace) == []
    assert p.run.output.versions.dataset_version == "sim-network-v1"


def test_tf1_v1_dossier_from_the_dataset_is_valid() -> None:
    run = DossierRun(v1(), facts=v1().inputs.facts)
    assert run.validate().model_dump() == {"valid": True, "errors": []}
    assert run.dossier.recommended_candidate_id == "ALT-AIR" and run.dossier.simulated_notice


def test_values_keep_their_own_references() -> None:
    p = v1()
    entry = p.trace.entry(alternative("ALT-SUEZ", "legs", 1, "adjustments", "TT-01", "DIS-RED-SEA", "hours"))
    refs = {(i.ref.kind, i.ref.id, i.ref.path) for i in entry.inputs}
    assert ("fact", "f-disruptions", "/0/duration_days") in refs  # one member of the disruptions fact
    quantity = p.trace.entry(alternative("ALT-AIR", "cost", "charge_quantities", "pallets"))
    assert {(i.ref.kind, i.ref.id, i.ref.path) for i in quantity.inputs} == {
        ("profile_parameter", "SHIP-TF1", "/quantity"), ("profile_parameter", "SHIP-TF1", "/packaging_profile")}
    released = p.trace.entry("/compliance_results/ALT-AIR/rule_results/GDP-STATUS-01")
    assert [(i.ref.id, i.ref.path) for i in released.inputs] == [("SHIP-TF1", "/released")]


def test_mode_selection_defaults_to_the_modes_that_have_profiles() -> None:
    (read,) = [i for i in v1().trace.entry(alternative("ALT-AIR", "arrival_day")).inputs if i.ref.kind == "config"] or [None]
    modes = v1().resolved.transport.mode_selection  # type: ignore[union-attr]
    assert modes.value == ["air", "ocean", "rail", "multimodal"] and modes.ref.kind == "config"
    assert modes.assumption_kind == "model_convention"
    assert "road" not in {m.mode_class.value for m in v1().ttce.unavailable_modes.values()}  # type: ignore[union-attr]
    del read


# --- Variants through facts (spec §11.2) ------------------------------------------------------------------------------


@pytest.mark.parametrize(("change", "ranks"), [
    ({"disruptions": [{**RED_SEA, "duration_days": 10}]},
     {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-SUEZ": 4, "ALT-CAPE": 5}),  # V2
    ({"disruptions": [{**RED_SEA, "duration_days": "unknown"}]},
     {"ALT-AIR": 1, "ALT-SEAAIR": 2, "ALT-RAIL": 3, "ALT-CAPE": 4, "ALT-SUEZ": None}),  # V4
])
def test_variants_from_facts(change: dict[str, Any], ranks: dict[str, int | None]) -> None:
    p = DatasetPipeline(tf1_facts(**change))
    assert {cid: c.rank for cid, c in p.planner.candidates.items()} == ranks
    assert validate_run_trace(p.document(), p.trace) == []


def test_v7_a_shipment_excursion_makes_every_candidate_non_compliant() -> None:
    excursion = [{"profile_id": None, "leg_index": None, "min_c": 12, "max_c": 12, "duration_hours": 6}]
    p = DatasetPipeline(tf1_facts(temperature_excursions=excursion))
    assert p.recommended is None and all("GDP-TEMP-04" in rules for rules in p.failing().values())


def test_an_ambient_override_replaces_the_climate_profile() -> None:
    cold = [{"element_id": "SEG-EURASIA-RAIL", "min_c": -30, "max_c": 5}]
    p = DatasetPipeline(tf1_facts(ambient_overrides=cold))
    assert p.failing()["ALT-RAIL"] == {"GDP-TEMP-04"}
    entry = p.trace.entry("/compliance_results/ALT-RAIL/rule_results/GDP-TEMP-04")
    assert ("fact", "f-ambient_overrides", "/0/min_c") in {(i.ref.kind, i.ref.id, i.ref.path) for i in entry.inputs}


def test_without_a_season_ambient_is_unknown_and_temp_04_has_insufficient_data() -> None:
    p = DatasetPipeline(tf1_facts(season=None))
    reasons = {cid: r.rule_results["GDP-TEMP-04"].reason for cid, r in p.compliance.items()}
    assert all(reason.startswith("insufficient_data") for reason in reasons.values())


# --- D3: the shipment with a route plan --------------------------------------------------------------------------------


def test_d3_shipment_facts_take_precedence_and_unknown_is_cited() -> None:
    p = DatasetPipeline(tf1_facts(shipment_quantity="unknown"))
    estimate = p.ttce.alternatives["ALT-AIR"]  # type: ignore[union-attr]
    assert estimate.status.value == "cost_unknown"
    pallets = p.trace.entry(alternative("ALT-AIR", "cost", "charge_quantities", "pallets"))
    assert ("fact", "f-shipment_quantity", None, "unknown") in [(i.ref.kind, i.ref.id, i.ref.path, i.value)
                                                                for i in pallets.inputs]


def test_d3_a_route_plan_without_any_shipment_values_is_refused() -> None:
    with pytest.raises(UnknownRecord, match="SHIP-NONE"):  # the record the route plan needs does not exist
        DatasetPipeline(tf1_facts(affected_shipment_id="SHIP-NONE"))
    p = v1()
    no_shipment = p.data.model_copy(update={"shipments": []})
    from app.analyzers.transport_disruption.inputs import transport_request

    with pytest.raises(RunInputsInvalid, match="D3"):
        transport_request(p.inputs, no_shipment)
    given = effective_inputs(tf1_facts(shipment_quantity=5000, packaging_profile={
        "units_per_pallet": 500, "gross_kg_per_pallet": 250, "pallets_per_container": 20}))
    assert transport_request(given, no_shipment).shipment.quantity.ref.id == "f-shipment_quantity"  # type: ignore[union-attr]


def test_undeclared_excursions_fail_closed() -> None:
    with pytest.raises(RunInputsInvalid, match="temperature_excursions"):
        DatasetPipeline(tf1_facts(temperature_excursions=None))


# --- No route plan: insulin and AC-19 ----------------------------------------------------------------------------------

NO_PLAN = {"current_node": None, "destination_node": None, "ready_day": None, "current_route_profile_id": None,
           "disruptions": None, "season": None, "temperature_excursions": None}


def insulin_facts(**changes: Any) -> list[Any]:
    return tf1_facts(**{**NO_PLAN, "opening_inventory": 4200, "daily_demand": 420, "safety_stock": 840,
                        "new_arrival_day": 12, "affected_shipment_id": "SHIP-INSULIN",
                        "candidate_options": copy.deepcopy(insulin_option_data()), **changes})


def test_insulin_from_facts_ranks_checks_and_recommends_opt_a() -> None:
    p = DatasetPipeline(insulin_facts())
    assert {cid: c.rank for cid, c in p.planner.candidates.items()} == {"OPT-B": 1, "OPT-A": 2, "OPT-C": 3}  # AC-02
    assert p.failing() == {"OPT-A": set(), "OPT-B": {"GDP-PARTNER-01"}, "OPT-C": set()}  # AC-03
    assert p.recommended == "OPT-A" and validate_run_trace(p.document(), p.trace) == []
    (read,) = p.planner.candidates["OPT-A"].arrival_day.supporting_inputs
    assert (read.ref.kind, read.ref.id, read.ref.path) == ("fact", "f-candidate_options", "/0/arrival_day")
    assert DossierRun(p, facts=p.inputs.facts).validate().valid  # AC-23, insulin part


def test_without_a_route_plan_the_options_must_be_declared() -> None:
    with pytest.raises(RunInputsInvalid, match="D4"):
        DatasetPipeline(insulin_facts(candidate_options=None))


def test_ac_19_from_derived_facts_and_no_options() -> None:
    facts = [*derived_facts(9, 6), fact("f-candidate_options", "candidate_options", [], None)]
    p = DatasetPipeline(facts)
    impact = p.baseline_impact
    assert (impact.days_of_cover.value, impact.breach_day.value, impact.stockout_day.value,  # type: ignore[union-attr]
            impact.total_unmet_demand.value) == (12, 11, 13, 500)  # type: ignore[union-attr]
    assert (p.planner.status, p.recommended) == ("no_candidates", None)
    assert validate_run_trace(p.document(), p.trace) == []
    assert DossierRun(p, facts=p.inputs.facts).validate().valid


# --- Malformed inputs are reported, never a raw error ------------------------------------------------------------------


@pytest.mark.parametrize(("change", "named"), [
    ({"scheduled_receipts": [5]}, "scheduled_receipts/0"),
    ({"scheduled_receipts": [{"day": 3}]}, "scheduled_receipts/0"),
    ({"ambient_overrides": [{"element_id": "SEG-CAPE", "min_c": 1}]}, "ambient_overrides/0"),
    ({"disruptions": [{"disruption_id": "D", "element_id": "SEG-CAPE", "start_day": 1, "duration_days": 2}]}, "route plan"),
    ({"disruptions": "closed"}, "disruptions must be a list"),
    ({"temperature_excursions": [{"leg_index": None, "min_c": 1, "max_c": 2, "duration_hours": 1, "extra": 1}]},
     "compliance inputs"),
    ({"candidate_options": [{"option_id": "X"}]}, "candidate_options"),
])
def test_malformed_inputs_are_run_inputs_invalid(change: dict[str, Any], named: str) -> None:
    with pytest.raises(RunInputsInvalid, match=named):
        DatasetPipeline(tf1_facts(**change))


def test_a_current_plan_that_is_never_estimated_is_refused_clearly() -> None:
    # Deselecting the current plan's mode leaves the baseline without Day A; the spec does not define it.
    from app.analyzers.transport_disruption.run import TransportRunError

    with pytest.raises(TransportRunError, match="current plan ALT-SUEZ is excluded"):
        DatasetPipeline(tf1_facts(mode_selection=["air"]))
