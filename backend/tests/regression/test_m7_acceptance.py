"""M7 acceptance criteria and dossier edge cases, cited by ID (AC-14): AC-11, AC-15, AC-34, AC-43, EC-DOS-01, EC-DOS-02.

The behaviour is built in `app.dossier`, `app.traces`, and the engine boundaries;
these tests check each criterion end to end on the TF-1 contract pipeline.
"""

import copy
from collections.abc import Iterator
from functools import cache
from typing import Any

from app.dossier.canonical import canonical_json
from app.models.common import Basis, Source
from app.models.output_layout import RECOMMENDED_CANDIDATE, candidate, compliance
from app.traces.closure import resolve_reference_closure
from tests.regression.test_tf1_variants import _variant
from tests.regression.tf1_network import tf1_v1_request
from tests.unit.compliance.contract_builders import Pipeline
from tests.unit.dossier.contract_builders import TF1_FACTS, DossierRun, fact


@cache
def v1() -> DossierRun:
    return DossierRun(Pipeline(tf1_v1_request()))


@cache
def v4() -> DossierRun:
    return DossierRun(Pipeline(_variant("V4")))


def _dicts(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _dicts(value)
    elif isinstance(node, list):
        for item in node:
            yield from _dicts(item)


# --- AC-15 (NFR-01): identical inputs give byte-identical outputs, trace, dossier, and version -----------------------


def test_ac_15_two_identical_runs_are_byte_identical() -> None:
    first, second = DossierRun(Pipeline(tf1_v1_request())), DossierRun(Pipeline(tf1_v1_request()))
    assert first.pipeline is not second.pipeline
    assert canonical_json(first.pipeline.document()) == canonical_json(second.pipeline.document())
    trace = [[e.model_dump(mode="json") for e in run.pipeline.trace.entries] for run in (first, second)]
    assert canonical_json(trace[0]) == canonical_json(trace[1])
    assert canonical_json(first.dossier.model_dump(mode="json")) == canonical_json(second.dossier.model_dump(mode="json"))
    assert first.dossier.dossier_version == second.dossier.dossier_version


# --- AC-43 (FR-TRC-01 to 05): the recommendation's trace -------------------------------------------------------------


def test_ac_43_recommendation_trace_links_keys_rules_and_inputs() -> None:
    p = v1().pipeline
    by_id = {e.trace_id: e for e in p.trace.entries}
    selection = p.trace.entry(RECOMMENDED_CANDIDATE)
    assert (selection.rule_id, p.recommended) == ("REC-SELECT-01", "ALT-AIR")
    closure = resolve_reference_closure(value_trace_id=selection.trace_id, inputs=[], entries=p.trace.entries)
    assert closure.errors == () and closure.references is not None
    reached = {by_id[t].output_ref: by_id[t] for t in closure.references.trace_ids}

    # Every candidate's rank and each of its ranking-key values.
    for cid in p.planner.candidates:
        assert candidate(cid, "rank") in reached
        for key in ("k1_prevents_stockout", "k2_maintains_safety_stock", "k3_total_unmet", "k4_arrival_day",
                    "k5_cost", "k6_candidate_id"):
            assert candidate(cid, "ranking_key_values", key) in reached, (cid, key)
    # The rule results the selection read (the recommended candidate's), and TT and TC rule IDs.
    for rule_id in p.compliance["ALT-AIR"].rule_results:
        assert compliance("ALT-AIR", "rule_results", rule_id) in reached
    rule_ids = {entry.rule_id for entry in reached.values()}
    assert any(r.startswith("TT-") for r in rule_ids) and any(r.startswith("TC-") for r in rule_ids)
    # Every supporting input in the closure carries its basis.
    assert all(isinstance(item.basis, Basis) for entry in reached.values() for item in entry.inputs)

    # Every candidate's rule results are traced in the same run and linked from the dossier (section 5).
    section_5 = {t for c in v1().dossier.sections[4].claims for t in c.references.trace_ids}
    for cid, result in p.compliance.items():
        for rule_id in result.rule_results:
            assert p.trace.entry(compliance(cid, "rule_results", rule_id)).trace_id in section_5


def test_ac_43_every_dossier_number_resolves_to_a_trace_or_a_direct_input() -> None:
    by_id = {e.trace_id: e for e in v1().pipeline.trace.entries}
    for section in v1().dossier.sections:
        for claim in section.claims:
            if claim.value is None or claim.basis == Basis.UNKNOWN:
                continue
            if claim.basis == Basis.DERIVED:
                assert claim.value.trace_id in by_id, claim.text  # a calculated number
            else:  # a number repeating a direct input: its fact, quote, or profile reference
                assert claim.supporting_inputs, claim.text
                assert all(i.ref.kind in ("fact", "quote", "profile_parameter") for i in claim.supporting_inputs), claim.text


# --- AC-11 (FR-API-20, NFR-07): source, basis, and supporting inputs on every record ----------------------------------


def test_ac_11_every_record_has_source_and_basis_and_derived_values_have_inputs() -> None:
    documents = [v1().pipeline.document(), [e.model_dump(mode="json") for e in v1().pipeline.trace.entries],
                 v1().dossier.model_dump(mode="json")]
    records = 0
    for document in documents:
        for node in _dicts(document):
            if "source" in node and isinstance(node["source"], str) and "basis" in node:
                records += 1
                assert node["source"] in (Source.SIMULATED.value, Source.USER_INPUT.value), node
                if node["basis"] == Basis.DERIVED.value and "supporting_inputs" in node:
                    assert node["supporting_inputs"], node
    for section in v1().dossier.sections:
        for claim in section.claims:
            assert claim.basis and claim.source
            if claim.basis == Basis.DERIVED:
                assert claim.supporting_inputs
    assert records > 100


# --- AC-34 (V4): closure duration unknown -----------------------------------------------------------------------------


def test_ac_34_v4_suez_unknown_baseline_unknown_and_listed() -> None:
    run = v4()
    suez = run.pipeline.ttce.alternatives["ALT-SUEZ"]
    assert suez.status.value == "transit_unknown" and suez.status_reason
    assert suez.arrival_day.value is None and suez.cost is not None and suez.cost.total.value is not None
    assert suez.cost.total.value.amount_minor == 450000
    planned = run.pipeline.planner.candidates["ALT-SUEZ"]
    assert planned.rank is None and planned.resulting_total_unmet_demand.value is None
    ranks = {cid: c.rank for cid, c in run.pipeline.planner.candidates.items() if c.rank is not None}
    assert sorted(ranks, key=ranks.__getitem__) == ["ALT-AIR", "ALT-SEAAIR", "ALT-RAIL", "ALT-CAPE"]
    assert [c.text for c in run.dossier.sections[2].claims][0] == "Current-plan arrival: Unknown"
    assert run.dossier.sections[2].content["impact"] == "unknown"
    assert any(u.startswith("ALT-SUEZ:") for u in run.dossier.sections[7].content["unknown_inputs"])  # type: ignore[union-attr]
    assert run.validate().valid


# --- EC-DOS-01: a material claim without a basis fails validation (AC-23) --------------------------------------------


def test_ec_dos_01_claim_without_basis_fails_validation() -> None:
    data = copy.deepcopy(v1().dossier.model_dump(mode="json"))
    del data["sections"][2]["claims"][0]["basis"]
    validation = v1().validate(data)
    # Not presented for approval: the orchestrator blocks PENDING_APPROVAL on valid = false (M9 audits it).
    assert not validation.valid and [(e.code, e.section) for e in validation.errors] == [("missing_basis", 3)]


# --- EC-DOS-02: all data simulated ------------------------------------------------------------------------------------


def test_ec_dos_02_all_simulated_data_gives_the_notice() -> None:
    simulated = [fact(f.fact_id, f.name, f.value, f.unit, basis="simulated", source="simulated") for f in TF1_FACTS]
    run = DossierRun(v1().pipeline, facts=simulated)
    assert run.dossier.simulated_notice
    assert run.dossier.sections[0].content["simulated_notice"] is True  # the dossier header
    assert run.dossier.sections[7].content["simulated_data_notice"]
