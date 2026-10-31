"""Supply options through the contract path, and runs with no candidates (owner decisions D1, D2, D4, 2026-11-01).

Insulin (spec §11.1): AC-02 (ranks B = 1, A = 2, C = 3), AC-03 (OPT-A and OPT-C
compliant; OPT-B fails exactly GDP-PARTNER-01; nine results each), and the
insulin part of AC-23 (a valid dossier recommending OPT-A; an injected claim
without a basis fails). AC-19 and EC-REC-01: no route plan and no options give
`no_candidates`, a traced null recommendation citing the declared empty list,
and a valid dossier saying no candidates were provided.
"""

import copy
from functools import cache
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.common import Basis, Source
from app.models.dossier_document import DossierBlocked
from app.models.output_layout import RECOMMENDED_CANDIDATE, candidate, compliance
from app.models.supply import SupplyOption
from app.traces.positions import validate_run_trace
from tests.regression.supply_pipeline import SupplyPipeline, insulin, insulin_option_data, supply_options
from tests.unit.dossier.contract_builders import DossierRun, fact
from tests.unit.interpreter.derived_builders import derived_facts

INSULIN_FACTS = [
    fact("f-product", "product_id", "INSULIN", None),
    fact("f-opening", "opening_inventory", 4200, "inventory_units"),
    fact("f-demand", "daily_demand", 420, "inventory_units_per_day"),
    fact("f-safety", "safety_stock", 840, "inventory_units"),
    fact("f-arrival", "new_arrival_day", 12, "day"),
    fact("f-receipts", "scheduled_receipts", [], "inventory_units"),
]


@cache
def run() -> SupplyPipeline:
    return insulin()


@cache
def dossier() -> DossierRun:
    return DossierRun(run(), facts=INSULIN_FACTS)


def edited(option_id: str, **compliance: Any) -> list[SupplyOption]:
    data = copy.deepcopy(insulin_option_data())
    for option in data:
        if option["option_id"] == option_id:
            option["compliance"].update(compliance)
    return supply_options(data)


def results(p: SupplyPipeline, option_id: str) -> dict[str, str]:
    return {rule: r.reason for rule, r in p.compliance[option_id].rule_results.items()}


# --- AC-02 and AC-03 through the contract path ----------------------------------------------------------------------


def test_ac_02_insulin_evaluations_and_ranks() -> None:
    found = {cid: (c.rank, c.prevents_stockout, c.maintains_safety_stock, c.resulting_breach_day.value,
                   c.resulting_stockout_day.value, c.resulting_total_unmet_demand.value)
             for cid, c in run().planner.candidates.items()}
    assert found == {"OPT-B": (1, True, True, None, None, 0), "OPT-A": (2, True, True, None, None, 0),
                     "OPT-C": (3, True, False, 9, None, 0)}
    assert all(c.candidate_kind == "supply_option" for c in run().planner.candidates.values())


def test_ac_03_insulin_compliance() -> None:
    assert run().failing() == {"OPT-A": set(), "OPT-B": {"GDP-PARTNER-01"}, "OPT-C": set()}
    assert all(len(r.rule_results) == 9 for r in run().compliance.values())
    assert results(run(), "OPT-B")["GDP-PARTNER-01"] == "not_met: supplier SUPPLIER-X is not qualified"
    assert run().recommended == "OPT-A"


def test_the_run_trace_covers_every_position() -> None:
    assert validate_run_trace(run().document(), run().trace) == []


def test_supply_values_are_echoed_from_the_option_record() -> None:
    opt_a = run().planner.candidates["OPT-A"]
    assert opt_a.arrival_day.trace_id is None and opt_a.arrival_day.value == 8
    (read,) = opt_a.arrival_day.supporting_inputs
    assert (read.ref.kind, read.ref.id, read.ref.path) == ("fact", "OPT-A", "/arrival_day")
    assert opt_a.cost.basis == Basis.UNKNOWN and opt_a.cost.value is None  # the fixture gives no cost
    assert opt_a.source == Source.SIMULATED


def test_the_option_clock_reads_a_and_the_option_as_a_receipt() -> None:
    entry = run().trace.entry(candidate("OPT-B", "inventory_impact", "projection"))
    paths = {(i.ref.kind, i.ref.id, i.ref.path) for i in entry.inputs}
    assert {("fact", "f-arrival", None), ("fact", "OPT-B", "/arrival_day"), ("fact", "OPT-B", "/quantity")} <= paths


def test_compliance_reads_the_option_record_by_path() -> None:
    entry = run().trace.entry(compliance("OPT-A", "rule_results", "GDP-PARTNER-02"))
    assert {i.ref.path for i in entry.inputs} == {"/compliance/source_site/gdp_authorized",
                                                  "/compliance/receiving_site/gdp_authorized"}
    entry = run().trace.entry(compliance("OPT-B", "rule_results", "GDP-PARTNER-01"))
    assert {i.ref.path for i in entry.inputs} == {"/compliance/carrier/qualified", "/compliance/supplier/qualified"}


# --- Insulin dossier (AC-23 insulin part, FR-TRN-09, EC-DOS-04) ------------------------------------------------------


def test_ac_23_insulin_dossier_is_valid_and_recommends_opt_a() -> None:
    d = dossier()
    assert d.validate().model_dump() == {"valid": True, "errors": []}
    assert d.dossier.recommended_candidate_id == "OPT-A"
    assert d.dossier.approvable_candidate_ids == ["OPT-A", "OPT-C"]
    assert all(c.basis for s in d.dossier.sections for c in s.claims)
    texts = {c.text for c in d.dossier.sections[2].claims}
    assert {"Days of cover: 10 day", "Safety-stock breach day: 9 day", "Stock-out day: 11 day",
            "Unmet demand before arrival: 420 inventory_units"} <= texts


def test_ac_23_injected_claim_without_basis_fails() -> None:
    data = copy.deepcopy(dossier().dossier.model_dump(mode="json"))
    del data["sections"][3]["claims"][0]["basis"]
    assert [(e.code, e.section) for e in dossier().validate(data).errors] == [("missing_basis", 4)]


def test_insulin_options_section_and_notes() -> None:
    options = dossier().dossier.sections[3]
    assert options.content["transport_note"] == "Not available: no route plan in this scenario"  # FR-TRN-09
    assert options.content["cost_note"] == "Not available: no candidate has a cost"  # EC-DOS-04
    texts = {c.text for c in options.claims}
    assert {"OPT-A quantity: 1260 inventory_units", "OPT-A arrival day: 8 day", "OPT-A cost: Unknown",
            "OPT-B rank: 1"} <= texts
    rationale = str(dossier().dossier.sections[5].content["rationale"])
    assert rationale.startswith("OPT-A is the highest-ranked compliant candidate (rank 2)")
    alternatives = {r["candidate_id"]: r["why"] for r in dossier().dossier.sections[6].content["candidates"]}  # type: ignore[union-attr]
    assert alternatives["OPT-B"] == "not compliant: fails GDP-PARTNER-01"


# --- D2 applicability and D1 missing data ----------------------------------------------------------------------------


def test_d2_a_stock_transfer_checks_its_transferring_site() -> None:
    p = SupplyPipeline(options=edited("OPT-A", source_site={"site_id": "SITE-B", "gdp_authorized": False}),
                       inventory=(4200, 420, 840), arrival=12)
    assert results(p, "OPT-A")["GDP-PARTNER-02"] == "not_met: source site SITE-B is not GDP-authorized"
    assert p.recommended == "OPT-C"  # the next-ranked compliant option


def test_d2_an_expedite_without_its_supplier_has_insufficient_data() -> None:
    p = SupplyPipeline(options=edited("OPT-C", supplier=None), inventory=(4200, 420, 840), arrival=12)
    assert results(p, "OPT-C")["GDP-PARTNER-01"] == "insufficient_data: supplier qualification unknown"


@pytest.mark.parametrize(("change", "rules"), [
    ({"tcu": None}, {"GDP-TEMP-01", "GDP-TEMP-03", "GDP-TEMP-04", "GDP-TRANSIT-01"}),
    ({"released": None}, {"GDP-STATUS-01"}),
    ({"batch_traceable": None}, {"GDP-TRACE-01"}),
    ({"declared_tcu_usage_hours": None}, {"GDP-TRANSIT-01"}),
    ({"carrier": None}, {"GDP-PARTNER-01"}),
    ({"receiving_site": None}, {"GDP-PARTNER-02"}),
    ({"expected_ambient_min_c": None}, {"GDP-TEMP-04"}),
])
def test_d1_a_null_value_fails_its_rules_with_insufficient_data(change: dict[str, Any], rules: set[str]) -> None:
    p = SupplyPipeline(options=edited("OPT-A", **change), inventory=(4200, 420, 840), arrival=12)
    failing = {rule: reason for rule, reason in results(p, "OPT-A").items() if not reason.startswith("met")}
    assert set(failing) == rules and all(r.startswith("insufficient_data") for r in failing.values())
    assert validate_run_trace(p.document(), p.trace) == []


def test_d1_usage_above_the_validated_duration_fails_transit() -> None:
    p = SupplyPipeline(options=edited("OPT-A", declared_tcu_usage_hours=80), inventory=(4200, 420, 840), arrival=12)
    assert results(p, "OPT-A")["GDP-TRANSIT-01"] == "not_met: TCU-INS-A used 80 h, above its validated 72 h"


def test_d1_a_user_entered_option_is_a_user_fact() -> None:
    p = SupplyPipeline(options=supply_options(insulin_option_data(), Source.USER_INPUT), inventory=(4200, 420, 840),
                       arrival=12)
    (read,) = p.planner.candidates["OPT-A"].arrival_day.supporting_inputs
    assert (read.ref.kind, read.basis) == ("fact", "user_provided") and p.recommended == "OPT-A"
    assert DossierRun(p, facts=INSULIN_FACTS).validate().valid


def test_d1_an_adapter_option_is_evaluated_but_its_dossier_claims_are_blocked() -> None:
    p = SupplyPipeline(options=supply_options(insulin_option_data(), kind="profile_parameter"),
                       inventory=(4200, 420, 840), arrival=12)
    assert p.recommended == "OPT-A" and validate_run_trace(p.document(), p.trace) == []
    with pytest.raises(DossierBlocked, match="profile_parameter"):
        DossierRun(p, facts=INSULIN_FACTS)


def test_unknown_current_plan_arrival_makes_options_not_evaluable() -> None:  # FR-TRN-05
    p = insulin(arrival="unknown")
    for c in p.planner.candidates.values():
        assert c.rank is None and "current plan's arrival is unknown" in (c.not_ranked_reason or "")
        assert {(i.ref.kind, i.ref.id) for i in c.resulting_total_unmet_demand.supporting_inputs} == {("fact", "f-arrival")}
    assert p.recommended is None and validate_run_trace(p.document(), p.trace) == []


@pytest.mark.parametrize("change", [
    {"option_type": "stock_transfer", "compliance": {"supplier": {"supplier_id": "S", "qualified": True}}},
    {"option_type": "expedite", "compliance": {"source_site": {"site_id": "S", "gdp_authorized": True}}},
    {"ref": {"kind": "quote", "id": "Q", "path": None}},
    {"basis": "assumption"},
    {"compliance": {"excursions": [{"leg_index": 2, "min_c": 3, "max_c": 5, "duration_hours": 1}]}},
])
def test_d1_d2_supply_option_records_hold_their_rules(change: dict[str, Any]) -> None:
    base = supply_options(insulin_option_data())[0].model_dump(mode="json")
    data = {**base, **{k: v for k, v in change.items() if k != "compliance"}}
    data["compliance"] = {**base["compliance"], **change.get("compliance", {})}
    if data["option_type"] != "stock_transfer" and "source_site" not in change.get("compliance", {}):
        data["compliance"]["source_site"] = None
    with pytest.raises(ValidationError):
        SupplyOption.model_validate(data)


def test_d4_the_declared_list_must_match_the_options() -> None:
    options = supply_options(insulin_option_data())
    with pytest.raises(ValidationError, match="declared list"):
        from app.models.recovery import PlannerRequest

        good = run().run.output  # a valid run exists; rebuild its Planner request with a mismatched list
        PlannerRequest.model_validate({
            "baseline_arrival": good.baseline_arrival.model_dump(mode="json"),
            **{name: {"value": v, "basis": "user_provided", "source": "user_input",
                      "ref": {"kind": "fact", "id": f"f-{name}", "path": None}, "supporting_inputs": [],
                      "assumption_kind": None, "rationale": None, "evidence_ids": []}
               for name, v in (("opening_inventory", 4200), ("daily_demand", 420), ("safety_stock", 840),
                               ("supply_option_list", ["OPT-A"]))},
            "scheduled_receipts": [], "transport_estimates": [],
            "supply_options": [o.model_dump(mode="json") for o in options]})


# --- AC-19 and EC-REC-01: no candidates -------------------------------------------------------------------------------


@cache
def ac19() -> DossierRun:
    facts = derived_facts(9, 6)  # opening 3,000, demand 250, safety stock 500, original arrival 9, delay 6
    return DossierRun(SupplyPipeline(options=[], inventory=(3000, 250, 500), arrival=None, facts=facts), facts=facts)


def test_ac_19_golden_values_and_no_recommendation() -> None:
    d = ac19()
    assert d.validate().valid
    arrival = d.dossier.sections[2].claims[0]
    assert (arrival.text, arrival.basis) == ("Current-plan arrival: 15 day", Basis.DERIVED)
    texts = {c.text for c in d.dossier.sections[2].claims}
    assert {"Days of cover: 12 day", "Safety-stock breach day: 11 day", "Stock-out day: 13 day",
            "Uncovered days before arrival: 2 day", "Unmet demand before arrival: 500 inventory_units",
            "Extra units to avoid a stock-out: 500 inventory_units", "Needed by (avoid a stock-out): 13 day",
            "Extra units to maintain safety stock: 1000 inventory_units",
            "Needed by (maintain safety stock): 11 day"} <= texts
    assert d.dossier.recommended_candidate_id is None
    (claim,) = d.dossier.sections[5].claims
    assert claim.text == "No candidates were provided, so there is no recommendation"


def test_ec_rec_01_null_recommendation_cites_the_declared_empty_list() -> None:
    p = ac19().pipeline
    assert (p.planner.status, p.planner.cost_comparability) == ("no_candidates", None)
    entry = p.trace.entry(RECOMMENDED_CANDIDATE)
    assert [(i.ref.kind, i.ref.id, i.value) for i in entry.inputs] == [("fact", "f-supply_options", [])]
    assert entry.intermediate_values["selected"] is None
    for number in (4, 5):
        section = ac19().dossier.sections[number - 1]
        assert not section.available and "No candidates were provided" in (section.not_available_reason or "")
    assert validate_run_trace(p.document(), p.trace) == []
