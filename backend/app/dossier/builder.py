"""Dossier Builder (FR-DOS-01, FR-DOS-04 to FR-DOS-07, FR-DOS-10; spec §7.7; contracts §10).

Pure: builds the ten sections from a `DossierRequest` and computes
`dossier_version` from the hash view (ADR-09A/B). Material numbers appear only as
claims (sections 1 and 3 to 7); section content holds labels, IDs, statuses,
reasons, and output pointers. Sections 3 and 4 hold the analyzer's claims. The
recommendation's rationale is a template over the ranking-key values and rule
results (FR-DOS-04). A section with nothing to show says "Not available" with a
reason; it is never filled with an estimate (FR-DOS-10).

Claim references are resolved by the injected resolver (`app.traces.closure`),
because this package does not import `app.traces`.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.dossier.canonical import compute_dossier_version
from app.models.audit import AuditEntry
from app.models.common import Basis, ClaimKind, ExtractionMethod, Source
from app.models.dossier import MaterialClaim
from app.models.dossier_document import (
    SECTION_TITLES,
    ClosureResolver,
    Dossier,
    DossierRequest,
    DossierBlocked,
    DossierSection,
    output_claim,
    value_claim,
)
from app.models.inventory import InventoryImpact
from app.models.facts import Fact
from app.models.output_layout import (
    RECOMMENDED_CANDIDATE,
    baseline_impact,
    by_code_point,
    candidate,
    compliance,
    derived_input,
    ranked_order,
)
from app.models.provenance import InputRef, TracedValue
from app.models.traces import TraceEntry, echo_from, trace_id_for, traced_from_entry

# Spec §9.7: stated in every dossier that uses the TTCE.
TTCE_LIMITATIONS = (
    "not calibrated against real carrier performance",
    "uses simulated delay tables, rate cards, and climate profiles unless the user overrides them",
    "checks departure-side weather only",
    "checks closures and capacity at leg boundaries, not partway through a leg",
    "does not model vessel or flight schedules, cut-off times, booking availability, carrier capacity, or time zones",
    "excludes the cost items listed in spec §9.3",
)
CLOCK_CONVENTION = "receipt_timing = start_of_day: a receipt on Day d serves Day d's demand (clock-v1)"
GDP_DEMO_THRESHOLDS = ("the gdp_cold_chain_demo v2 thresholds (2–8 °C product range, freezing limit) are illustrative "
                       "model assumptions, not verified regulatory requirements")
SIMULATED_NOTICE = "SIMULATED DATA: some values come from simulated fixtures or the simulated network dataset."
NO_COST_NOTE = "Not available: no candidate has a cost"  # EC-DOS-04
NO_CANDIDATES = "No candidates were provided: no transport alternative and no supply option (EC-REC-01)."
AUDIT_NOT_AVAILABLE = ("The audit history is rendered live from the decision's audit log by the orchestrator (M9); "
                       "it is outside the hashed content (ADR-09B).")
NO_AUDIT_ENTRIES = "The decision's audit log has no entries yet."

# Fallback claim kind by unit for numeric facts the analyzer schema does not declare. `day` is absent: it
# measures both day numbers (dates) and counts of days (durations), so only the schema can say which.
FACT_KINDS: dict[str | None, ClaimKind] = {
    "inventory_units": ClaimKind.QUANTITY, "inventory_units_per_day": ClaimKind.QUANTITY,
    "hours": ClaimKind.DURATION, "minor_units": ClaimKind.COST,
}
KEY_TEXT = {"k1_prevents_stockout": "prevents a stock-out", "k2_maintains_safety_stock": "maintains safety stock",
            "k3_total_unmet": "lower unmet demand", "k4_arrival_day": "earlier arrival", "k5_cost": "lower cost",
            "k6_candidate_id": "candidate ID order"}


def _section(number: int, claims: list[MaterialClaim], content: dict[str, Any], reason: str | None = None) -> DossierSection:
    return DossierSection(number=number, title=SECTION_TITLES[number], available=reason is None,
                          not_available_reason=reason, claims=claims if reason is None else [], content=content)


def _fact_claims(request: DossierRequest, resolve: ClosureResolver) -> tuple[list[MaterialClaim], list[dict[str, Any]]]:
    """Section 1: one claim per numeric fact value (or per receipt day and quantity); other facts are listed.

    A direct input is echoed by its fact reference; a derived fact is its SEN-DER-01 traced value.
    """
    claims, listed = [], []
    entries = {entry.output_ref: entry for entry in request.trace}
    for fact in request.scenario_facts:
        row: dict[str, Any] = {"fact_id": fact.fact_id, "name": fact.name, "basis": fact.basis.value,
                               "source": fact.source.value, "unit": fact.unit}
        numeric = isinstance(fact.value, int) and not isinstance(fact.value, bool) or fact.value == "unknown"
        kind = request.fact_claim_kinds.get(fact.name) or FACT_KINDS.get(fact.unit)
        if numeric and kind is None and fact.unit == "day":
            raise DossierBlocked(f"fact {fact.fact_id!r} ({fact.name}) is in days, but its claim kind is not declared")
        if numeric and kind is not None:
            value = (_derived_value(fact, entries) if fact.extraction_method == ExtractionMethod.DERIVED else
                     echo_from(InputRef(kind="fact", id=fact.fact_id, path=None), value=fact.value, unit=fact.unit,
                               basis=fact.basis, source=fact.source))
            claim = value_claim(section=1, kind=kind, key=f"fact/{fact.fact_id}",
                                text=f"{fact.name}: {_shown(value.value, fact.unit)}", value=value, resolve=resolve)
            claims.append(claim)
            row["claim_id"] = claim.claim_id
        elif isinstance(fact.value, list) and all(isinstance(r, dict) and {"day", "quantity"} <= set(r) for r in fact.value):
            row["claim_ids"] = []
            for index, receipt in enumerate(fact.value):
                for field, kind, unit in (("day", ClaimKind.DATE, "day"), ("quantity", ClaimKind.QUANTITY, fact.unit)):
                    value = echo_from(InputRef(kind="fact", id=fact.fact_id, path=f"/{index}/{field}"),
                                      value=receipt[field], unit=unit, basis=fact.basis, source=fact.source)
                    claim = value_claim(section=1, kind=kind, key=f"fact/{fact.fact_id}/{index}/{field}",
                                        text=f"{fact.name} {index + 1} {field}: {_shown(receipt[field], unit)}",
                                        value=value, resolve=resolve)
                    claims.append(claim)
                    row["claim_ids"].append(claim.claim_id)
        else:
            row["value"] = fact.value  # an identifier, code, or flag: not a material number
        listed.append(row)
    return claims, listed


def _derived_value(fact: Fact, entries: Mapping[str, TraceEntry]) -> "TracedValue[Any]":
    entry = entries.get(derived_input(fact.name))
    if entry is None or entry.intermediate_values.get("fact_id") != fact.fact_id:
        raise DossierBlocked(f"derived fact {fact.fact_id!r} has no SEN-DER-01 trace entry (FR-DOS-02)")
    return traced_from_entry(entry, fact.value, unit=fact.unit, basis=Basis.DERIVED)


def _shown(value: Any, unit: str | None) -> str:
    return "Unknown" if value is None or value == "unknown" else (f"{value} {unit}" if unit else str(value))


def _evidence(request: DossierRequest) -> DossierSection:
    if not request.evidence_records:
        return _section(2, [], {}, "No evidence records are attached to this scenario.")
    return _section(2, [], {"records": [
        {"evidence_id": r.evidence_id, "source_type": r.source_type.value, "source_reference": r.source_reference,
         "locator": r.locator, "locator_unavailable_reason": r.locator_unavailable_reason,
         "published_at": r.published_at, "observed_at": r.observed_at, "retrieved_at": r.retrieved_at,
         "verification_status": r.verification_status.value, "limitations": r.limitations, "source": r.source.value}
        for r in request.evidence_records]})


def _baseline(request: DossierRequest, claims: list[MaterialClaim]) -> DossierSection:
    impact = request.baseline_impact
    content: dict[str, Any] = {"impact": "known" if isinstance(impact, InventoryImpact) else "unknown"}
    if isinstance(impact, InventoryImpact):
        pointer = baseline_impact("projection")
        content["projection"] = {"output_ref": pointer, "trace_id": trace_id_for(pointer)}
    else:
        content["unknown_reason"] = impact.reason
    return _section(3, claims, content)


def _options(request: DossierRequest, claims: list[MaterialClaim]) -> DossierSection:
    transport = request.transport_estimates
    rows = []
    for cid in by_code_point(request.recovery.candidates):
        c = request.recovery.candidates[cid]
        estimate = transport.alternatives.get(cid) if transport else None
        rows.append({
            "candidate_id": cid, "candidate_kind": c.candidate_kind.value, "is_current_plan": c.is_current_plan,
            "evaluable": c.evaluable, "not_ranked_reason": c.not_ranked_reason,
            "compliance_status": request.compliance_results[cid].compliance_status,
            "mode_class": None if estimate is None else estimate.mode_class.value,
            "estimate_status": None if estimate is None else estimate.status.value,
            "status_reason": None if estimate is None else estimate.status_reason,
            "legs": [] if estimate is None else [
                {"leg_index": leg.leg_index, "from_node": leg.from_node, "to_node": leg.to_node,
                 "segment_id": leg.segment_id, "mode": leg.mode.value} for leg in estimate.legs],
            "cost_not_available_reason": None if c.cost.value is not None else _cost_reason(c.cost),
        })
    has_cost = any(c.cost.value is not None for c in request.recovery.candidates.values())
    content: dict[str, Any] = {
        "transport_note": request.transport_section_note, "candidates": rows,
        "cost_note": None if has_cost else NO_COST_NOTE,
        "unavailable_modes": [] if transport is None else [
            {"mode_class": m.mode_class.value, "reason": m.reason} for m in transport.unavailable_modes.values()]}
    return _section(4, claims, content, None if request.recovery.candidates else NO_CANDIDATES)


def _cost_reason(cost: "TracedValue[Any]") -> str:
    """Why a candidate's cost column says "Not available" (EC-DOS-04)."""
    if cost.unknown_reason:
        return cost.unknown_reason
    return "not applicable" if cost.null_meaning == "not_applicable" else "no cost is known"


def _compliance(request: DossierRequest, entries: Mapping[str, TraceEntry], resolve: ClosureResolver) -> DossierSection:
    claims = []
    pack: dict[str, Any] = {}
    for cid in by_code_point(request.compliance_results):
        result = request.compliance_results[cid]
        pack = {"rule_pack_id": result.rule_pack_id, "rule_pack_version": result.rule_pack_version,
                "rule_set_version": result.rule_set_version}
        for rule_id, rule in result.rule_results.items():
            verdict = "passes" if rule.passed else "fails"
            claims.append(output_claim(section=5, kind=ClaimKind.COMPLIANCE_RESULT, key=f"{cid}/{rule_id}",
                                       text=f"{cid} {verdict} {rule_id}: {rule.reason}",
                                       pointer=compliance(cid, "rule_results", rule_id),
                                       value={"passed": rule.passed, "reason": rule.reason}, entries=entries, resolve=resolve))
        claims.append(output_claim(section=5, kind=ClaimKind.COMPLIANCE_RESULT, key=f"{cid}/compliant",
                                   text=f"{cid} is {'compliant' if result.compliant else 'not compliant'}",
                                   pointer=compliance(cid, "compliant"), value=result.compliant, entries=entries,
                                   resolve=resolve))
    content = {**pack, "statuses": {cid: r.compliance_status for cid, r in sorted(request.compliance_results.items())}}
    return _section(5, claims, content, None if request.compliance_results else NO_CANDIDATES)


def _ranks(request: DossierRequest) -> dict[str, int | None]:
    return {cid: c.rank for cid, c in request.recovery.candidates.items()}


def _rank_claim(section: int, cid: str, request: DossierRequest, entries: Mapping[str, TraceEntry],
                resolve: ClosureResolver) -> MaterialClaim:
    rank = request.recovery.candidates[cid].rank
    return output_claim(section=section, kind=ClaimKind.NUMBER, key=f"{cid}/rank", text=f"{cid} rank: {rank}",
                        pointer=candidate(cid, "rank"), value=rank, entries=entries, resolve=resolve)


def _recommendation(request: DossierRequest, entries: Mapping[str, TraceEntry], resolve: ClosureResolver) -> DossierSection:
    recommended = request.recommended_candidate_id
    selection = {"output_ref": RECOMMENDED_CANDIDATE, "trace_id": trace_id_for(RECOMMENDED_CANDIDATE)}
    if recommended is None:
        none_given = not request.recovery.candidates
        text = ("No candidates were provided, so there is no recommendation" if none_given
                else "No ranked candidate is compliant, so there is no recommendation")
        claim = output_claim(section=6, kind=ClaimKind.COMPLIANCE_RESULT, key="recommendation", text=text,
                             pointer=RECOMMENDED_CANDIDATE, value=None, entries=entries, resolve=resolve)
        rationale = NO_CANDIDATES if none_given else "No ranked candidate passes every rule (REC-SELECT-01)."
        return _section(6, [claim], {"recommended_candidate_id": None, "selection": selection, "rationale": rationale})
    c = request.recovery.candidates[recommended]
    result = request.compliance_results[recommended]
    claims = [_rank_claim(6, recommended, request, entries, resolve),
              value_claim(section=6, kind=ClaimKind.DATE, key=f"{recommended}/arrival_day",
                          text=f"{recommended} arrival: Day {c.arrival_day.value}", value=c.arrival_day, resolve=resolve),
              value_claim(section=6, kind=ClaimKind.QUANTITY, key=f"{recommended}/unmet",
                          text=f"{recommended} unmet demand before arrival: {c.resulting_total_unmet_demand.value} "
                               f"{c.resulting_total_unmet_demand.unit}", value=c.resulting_total_unmet_demand,
                          resolve=resolve),
              output_claim(section=6, kind=ClaimKind.COMPLIANCE_RESULT, key=f"{recommended}/compliant",
                           text=f"{recommended} passes all {len(result.rule_results)} rules",
                           pointer=compliance(recommended, "compliant"), value=True, entries=entries, resolve=resolve)]
    if c.cost.value is not None:
        claims.append(value_claim(section=6, kind=ClaimKind.COST, key=f"{recommended}/cost",
                                  text=f"{recommended} cost: {c.cost.value.amount_minor} {c.cost.value.currency} minor units",
                                  value=c.cost, resolve=resolve))
    keys = c.ranking_key_values
    assert keys is not None
    rationale = (f"{recommended} is the highest-ranked compliant candidate (rank {c.rank}): it "
                 f"{'prevents' if keys.k1_prevents_stockout else 'does not prevent'} a stock-out, "
                 f"{'maintains' if keys.k2_maintains_safety_stock else 'does not maintain'} safety stock, leaves "
                 f"{keys.k3_total_unmet} inventory units unmet, arrives on Day {keys.k4_arrival_day}, costs "
                 f"{'an unknown amount' if keys.k5_cost == 'unknown' else f'{keys.k5_cost} minor units'}, and passes "
                 f"all {len(result.rule_results)} rules of {result.rule_pack_id} {result.rule_pack_version}.")
    return _section(6, claims, {"recommended_candidate_id": recommended, "selection": selection, "rationale": rationale,
                                "rationale_claim_ids": [claim.claim_id for claim in claims]})


def _deciding_key(request: DossierRequest, cid: str, recommended: str | None) -> str | None:
    if recommended is None:
        return None
    mine = request.recovery.candidates[cid].ranking_key_values
    best = request.recovery.candidates[recommended].ranking_key_values
    if mine is None or best is None:
        return None
    return next((KEY_TEXT[k] for k in KEY_TEXT if getattr(mine, k) != getattr(best, k)), None)


def _alternatives(request: DossierRequest, entries: Mapping[str, TraceEntry], resolve: ClosureResolver) -> DossierSection:
    recommended = request.recommended_candidate_id
    claims, rows = [], []
    for cid in ranked_order(_ranks(request)):
        if cid == recommended:
            continue
        c, result = request.recovery.candidates[cid], request.compliance_results[cid]
        row: dict[str, Any] = {"candidate_id": cid, "compliant": result.compliant,
                               "failing_rules": [r for r, v in result.rule_results.items() if not v.passed]}
        if c.rank is None:
            row["why"] = f"not ranked: {c.not_ranked_reason}"
        else:
            claims.append(_rank_claim(7, cid, request, entries, resolve))
            if not result.compliant:
                row["why"] = f"not compliant: fails {', '.join(row['failing_rules'])}"
            elif recommended is not None:
                row["why"] = f"ranks below {recommended} on {_deciding_key(request, cid, recommended)}"
            else:
                row["why"] = "ranked, compliant"
        rows.append(row)
    transport = request.transport_estimates
    unavailable = [] if transport is None else [{"mode_class": m.mode_class.value, "reason": m.reason}
                                                for m in transport.unavailable_modes.values()]
    if not rows and not unavailable:
        return _section(7, [], {}, "There is no other candidate and no unavailable mode.")
    return _section(7, claims, {"candidates": rows, "unavailable_modes": unavailable})


def _limitations(request: DossierRequest, simulated: bool) -> DossierSection:
    transport = request.transport_estimates
    estimates = list(transport.alternatives.values()) if transport else []
    unknown = [f"{e.profile_id}: {e.status_reason}" for e in estimates if e.status.value in ("transit_unknown", "cost_unknown")]
    if not isinstance(request.baseline_impact, InventoryImpact):
        unknown.append(f"baseline impact: {request.baseline_impact.reason}")
    unknown += [f"{f.name}: unknown" for f in request.scenario_facts if f.value == "unknown"]
    unknown += [f"{cid}: {c.not_ranked_reason}" for cid, c in sorted(request.recovery.candidates.items()) if c.not_ranked_reason]
    quotes = [e.quote_usage.note for e in estimates
              if e.quote_usage is not None and e.quote_usage.outcome in ("expired_not_used", "used_validity_unknown")]
    excluded = next((e.cost.excluded_items for e in estimates if e.cost is not None), [])
    packs = {r.rule_pack_id for r in request.compliance_results.values()}
    content: dict[str, Any] = {
        "user_assumptions": [{"fact_id": f.fact_id, "name": f.name, "rationale": f.rationale}
                             for f in request.scenario_facts if f.basis == Basis.ASSUMPTION],
        "model_conventions": [CLOCK_CONVENTION] + ([GDP_DEMO_THRESHOLDS] if "gdp_cold_chain_demo" in packs else []),
        "unverified_evidence": [r.evidence_id for r in request.evidence_records if r.verification_status.value == "unverified"],
        "evidence_limitations": [{"evidence_id": r.evidence_id, "limitations": r.limitations} for r in request.evidence_records],
        "unknown_inputs": unknown,
        "quote_validity": quotes,
        "model_versions": request.versions.model_dump(mode="json"),
        "ttce_limitations": list(TTCE_LIMITATIONS) if transport is not None else [],
        "excluded_cost_items": list(excluded),
        "simulated_data_notice": SIMULATED_NOTICE if simulated else None,
    }
    return _section(8, [], content)


class AuditHistoryInvalid(ValueError):
    """The audit entries are not one decision's log in order (D6)."""


AUDIT_ROW_FIELDS = ("audit_id", "timestamp", "actor", "action", "previous_state", "new_state", "variant_id", "run_id",
                    "dossier_version", "source")


def audit_section(entries: Sequence[AuditEntry] | None, decision_id: str | None = None) -> DossierSection:
    """Section 10 from one decision's audit entries (D6). No claims; outside the hash (ADR-09B).

    Every entry has the decision's ID (`decision_id`, or the first entry's when not given), and
    `audit_id` strictly increases. `None` means no audit log exists yet.
    """
    if entries is None:
        return _section(10, [], {}, AUDIT_NOT_AVAILABLE)
    if not entries:
        return _section(10, [], {}, NO_AUDIT_ENTRIES)
    decision = decision_id if decision_id is not None else entries[0].decision_id
    if decision is None or any(entry.decision_id != decision for entry in entries):
        raise AuditHistoryInvalid(f"every audit entry must have the decision's ID {decision!r}")
    if any(later.audit_id <= earlier.audit_id for earlier, later in zip(entries, entries[1:])):
        raise AuditHistoryInvalid("audit entries must be in strictly increasing audit_id order")
    rows = [{name: entry.model_dump(mode="json")[name] for name in AUDIT_ROW_FIELDS} for entry in entries]
    return _section(10, [], {"decision_id": decision, "entries": rows})


def with_audit_history(dossier: Dossier, entries: Sequence[AuditEntry], *, decision_id: str) -> Dossier:
    """The dossier with section 10 rendered from the decision's audit log when it is read (D6).

    Section 10 is outside the hash, so `dossier_version` never changes.
    """
    sections = [*dossier.sections[:9], audit_section(entries, decision_id), *dossier.sections[10:]]
    return dossier.model_copy(update={"sections": sections})


def build_dossier(request: DossierRequest, *, resolve: ClosureResolver) -> Dossier:
    """The ten-section dossier for one run, with its `dossier_version`. Raises `DossierBlocked` instead of inventing."""
    entries = {entry.output_ref: entry for entry in request.trace}
    fact_claims, facts = _fact_claims(request, resolve)
    analyzer = {3: [c for c in request.analyzer_claims if c.section == 3], 4: [c for c in request.analyzer_claims if c.section == 4]}
    sections = [_section(1, fact_claims, {"scenario_type": request.scenario_type.value,
                                          "scenario_subtype": None if request.scenario_subtype is None
                                          else request.scenario_subtype.value, "facts": facts}),
                _evidence(request), _baseline(request, analyzer[3]), _options(request, analyzer[4]),
                _compliance(request, entries, resolve), _recommendation(request, entries, resolve),
                _alternatives(request, entries, resolve)]
    sources = {claim.source for section in sections for claim in section.claims}
    sources |= {fact.source for fact in request.scenario_facts} | {r.source for r in request.evidence_records}
    simulated = Source.SIMULATED in sources
    sections[0] = _section(1, fact_claims, {**sections[0].content, "simulated_notice": simulated})
    approvable = by_code_point(cid for cid, r in request.compliance_results.items() if r.compliant)
    approval = {"required_role": "approver", "approvable_candidate_ids": approvable,
                "required_acknowledgements": list(request.required_acknowledgements)}
    sections += [_limitations(request, simulated), _section(9, [], approval), audit_section(request.audit_history)]
    common = {"versions": request.versions, "recommended_candidate_id": request.recommended_candidate_id,
              "approvable_candidate_ids": approvable, "required_role": "approver", "simulated_notice": simulated,
              "run_id": request.run_id, "variant_id": request.variant_id, "generated_at": request.now}
    version = compute_dossier_version({"sections": [s.model_dump(mode="json") for s in sections],
                                       "versions": request.versions.model_dump(mode="json")})
    sections[8] = _section(9, [], {**approval, "dossier_version": version})
    return Dossier(sections=sections, dossier_version=version, **common)
