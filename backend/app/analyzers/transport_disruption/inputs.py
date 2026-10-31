"""Map a run's effective inputs and reference data onto the analyzer's run inputs (M8 batch 8B; contracts §3.4, §3.6).

Every value keeps its own reference (C-10): a scenario value is its fact; a
member of a list-valued fact (a disruption, a weather condition, a scheduled
receipt, a candidate option, an ambient override) is that fact at the member's
index ("/0"); a dataset value is its `profile_parameter` record at a path.

Spec defaults with no fact behind them are `config` inputs of this analyzer
(`transport_disruption-v1`), basis `assumption` (model convention), which are
never propagated as a source (C-10: configuration excluded):
- `mode_selection`: all modes that have profiles (spec §10.4);
- `excluded_profile_ids`: none;
- with a route plan and no `candidate_options`: no supply options (D4); without
  a route plan the list must be declared, because "no candidates" cites it;
- expected ambient without a season and without an override: unknown, so
  GDP-TEMP-04 reports insufficient data.

Declared temperature excursions have no default: with a route plan they are a
required input, an empty list included (owner decision 2026-11-01), because
GDP-TEMP-02 reads nothing else and "none declared" must be citable.

Workspace inputs (owner decision 2026-11-01): `excluded_profile_ids` (a list of
profile IDs), `rate_overrides` (members `{profile_id, leg_index, code, rate}`;
`leg_index` is 1-based (P-19), and `{profile_id, leg_index: null, code:
"change_fee", rate}` overrides the change fee), and `quotes` (members
`{quote_id, profile_id, validity: {valid_from_day, valid_until_day} | "unknown",
total_amount: {amount_minor, currency}, quoted_transit_hours?}`). A quote is a
`quote` record (its own reference kind) with the fact's basis and source; an
overridden rate is read from the override fact's member.

D3: a route plan's shipment quantity and packaging come from their facts
("unknown" included), else from the affected shipment's dataset record.
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from app.analyzers.transport_disruption.schema import ANALYZER_VERSION
from app.models.common import AssumptionKind, Basis, ExtractionMethod, ModeClass, Source, changed
from app.models.compliance import ComplianceRequest, RulePackConfig
from app.models.facts import Fact
from app.models.inventory import ClockReceipt
from app.models.provenance import InputRef, InputValue, TracedValue, propagate_source
from app.models.reference import ReferenceData, ShipmentRecord
from app.models.run_outputs import RulePackSelection
from app.models.supply import SupplyOption
from app.models.traces import placeholder_from, trace_id_for
from app.models.transport import TtceResult
from app.models.ttce_request import TtceRequest, _Record
from app.models.versions import VersionSet
from app.models.workspace import EffectiveInputs


class RunInputsInvalid(ValueError):
    """The effective inputs cannot be mapped without guessing; the clarification loop must resolve this first."""


_WHOLE = object()


def fact_input(fact: Fact, path: str | None = None, value: Any = _WHOLE) -> "InputValue[Any]":
    """A fact (or one member of a list fact, at `path`) as an input; `value` narrows what is read of it."""
    return InputValue(value=fact.value if value is _WHOLE else value, basis=fact.basis, source=fact.source,
                      ref=InputRef(kind="fact", id=fact.fact_id, path=path),
                      supporting_inputs=list(fact.supporting_inputs) if path is None else [],
                      assumption_kind=fact.assumption_kind, rationale=fact.rationale, evidence_ids=list(fact.evidence_ids))


def record_input(record: _Record, path: str, value: Any) -> "InputValue[Any]":
    """A value inside a dataset record, at its path (P-07)."""
    return InputValue(value=value, basis=record.basis, source=record.source,
                      ref=InputRef(kind=record.ref.kind, id=record.ref.id, path=path), supporting_inputs=[],
                      assumption_kind=None, rationale=None, evidence_ids=[])


def default_input(name: str, value: Any) -> "InputValue[Any]":
    """A spec default with no fact behind it: analyzer configuration, never a propagated source (C-10)."""
    unknown = value == "unknown"
    return InputValue(value=value, basis=Basis.UNKNOWN if unknown else Basis.ASSUMPTION, source=Source.SIMULATED,
                      ref=InputRef(kind="config", id=ANALYZER_VERSION, path=f"/defaults/{name}"), supporting_inputs=[],
                      assumption_kind=None if unknown else AssumptionKind.MODEL_CONVENTION, rationale=None, evidence_ids=[])


def _member(fact: Fact, index: int) -> dict[str, Any]:
    """Record-level fields for one member of a list fact."""
    return {"ref": {"kind": "fact", "id": fact.fact_id, "path": f"/{index}"}, "basis": fact.basis.value,
            "source": fact.source.value}


def _list(inputs: EffectiveInputs, name: str) -> tuple[Fact | None, list[Any]]:
    fact = inputs.get(name)
    if fact is None:
        return None, []
    if not isinstance(fact.value, list):
        raise RunInputsInvalid(f"{name} must be a list")
    return fact, fact.value


def _members(fact: Fact | None, rows: list[Any], keys: Sequence[str]) -> None:
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping) or not set(keys) <= set(row):
            raise RunInputsInvalid(f"{fact.name if fact else '?'}/{index} must be an object with {list(keys)}")


@contextmanager
def _invalid(what: str) -> Iterator[None]:
    """A model error in a mapped input is reported as that input being invalid, never a raw error."""
    try:
        yield
    except RunInputsInvalid:
        raise
    except ValueError as exc:  # model validation errors are ValueErrors
        detail = " ".join(str(exc).splitlines()[1:3]).strip() or str(exc)
        raise RunInputsInvalid(f"{what} is invalid: {detail}") from exc


def _require(inputs: EffectiveInputs, name: str) -> Fact:
    fact = inputs.get(name)
    if fact is None:
        raise RunInputsInvalid(f"{name} is required (spec §10.4)")
    return fact


def _shipment(inputs: EffectiveInputs, data: ReferenceData) -> ShipmentRecord | None:
    shipment_id = inputs.get("affected_shipment_id")
    return next((s for s in data.shipments if shipment_id is not None and s.shipment_id == shipment_id.value), None)


# --- TTCE request ------------------------------------------------------------------------------------------------


def transport_request(inputs: EffectiveInputs, data: ReferenceData) -> TtceRequest | None:
    """The TTCE request for the route plan, or None without one (FR-TRN-09)."""
    current = inputs.get("current_node")
    if current is None:
        return None
    destination, ready = _require(inputs, "destination_node"), _require(inputs, "ready_day")
    plan = _require(inputs, "current_route_profile_id")
    profiles = [p for p in data.route_profiles
                if p.origin_node == current.value and p.destination_node == destination.value]
    modes = inputs.get("mode_selection")
    classes = {p.mode_class for p in profiles}
    mode_selection = fact_input(modes) if modes is not None else default_input(
        "mode_selection", [m.value for m in ModeClass if m in classes])
    disruptions_fact, disruptions = _list(inputs, "disruptions")
    weather_fact, weather = _list(inputs, "weather_conditions")
    shipment = _shipment(inputs, data)
    quantity, packaging = inputs.get("shipment_quantity"), inputs.get("packaging_profile")
    if (quantity is None or packaging is None) and shipment is None:
        raise RunInputsInvalid("a route plan needs the shipment quantity and packaging (D3), from facts or the "
                               "affected shipment's record")
    shipment_values = {
        "quantity": fact_input(quantity) if quantity is not None else record_input(shipment, "/quantity", shipment.quantity),  # type: ignore[arg-type]
        "packaging_profile": fact_input(packaging) if packaging is not None else record_input(
            shipment, "/packaging_profile", shipment.packaging_profile.model_dump(mode="json")),  # type: ignore[union-attr, arg-type]
    }
    analysis = inputs.get("analysis_start_date")

    def event(fact: Fact, index: int, raw: Any, fields: Sequence[str]) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            raise RunInputsInvalid(f"{fact.name}/{index} must be an object")
        values = {name: None if raw.get(name) is None else fact_input(fact, f"/{index}/{name}", raw[name])
                  for name in fields}
        return {**_member(fact, index), **{k: v for k, v in raw.items() if k not in fields}, **values}

    payload = {
        "ready_day": fact_input(ready).model_dump(mode="json"),
        "current_node": fact_input(current).model_dump(mode="json"),
        "destination_node": fact_input(destination).model_dump(mode="json"),
        "route_profiles": [_with_overrides(p.model_dump(mode="json"), inputs) for p in profiles],
        "current_plan_profile_id": fact_input(plan).model_dump(mode="json"),
        "mode_selection": mode_selection.model_dump(mode="json"),
        "excluded_profile_ids": (fact_input(excluded) if (excluded := inputs.get("excluded_profile_ids")) is not None
                                 else default_input("excluded_profile_ids", [])).model_dump(mode="json"),
        "nodes": [n.model_dump(mode="json") for n in data.nodes],
        "segments": [s.model_dump(mode="json") for s in data.segments],
        "disruptions": [_json(event(disruptions_fact, i, d, ("start_day", "duration_days", "capacity_pct")))  # type: ignore[arg-type]
                        for i, d in enumerate(disruptions)],
        "weather_conditions": [_json(event(weather_fact, i, w, ("start_day", "duration_days")))  # type: ignore[arg-type]
                               for i, w in enumerate(weather)],
        "shipment": {name: value.model_dump(mode="json") for name, value in shipment_values.items()},
        "quotes": _quotes(inputs),
        "analysis_start_date": None if analysis is None else analysis.value,
    }
    with _invalid("the route plan (disruptions, weather_conditions, shipment, or mode_selection)"):
        return TtceRequest.model_validate(payload)


def _with_overrides(profile: dict[str, Any], inputs: EffectiveInputs) -> dict[str, Any]:
    """The profile's rates and change fee, with each user override read from its fact member (FR-WS-03)."""
    fact, rows = _list(inputs, "rate_overrides")
    _members(fact, rows, ("profile_id", "leg_index", "code", "rate"))
    for i, row in enumerate(rows):
        if row["profile_id"] != profile["profile_id"]:
            continue
        value = fact_input(fact, f"/{i}/rate", row["rate"]).model_dump(mode="json")  # type: ignore[arg-type]
        if row["leg_index"] is None and row["code"] == "change_fee":
            profile["change_fee"] = value
            continue
        legs = profile["legs"]
        if not isinstance(row["leg_index"], int) or not 1 <= row["leg_index"] <= len(legs):
            raise RunInputsInvalid(f"rate_overrides/{i}: {profile['profile_id']} has no leg {row['leg_index']}")
        items = [item for item in legs[row["leg_index"] - 1]["cost_items"] if item["code"] == row["code"]]
        if not items:
            raise RunInputsInvalid(f"rate_overrides/{i}: leg {row['leg_index']} of {profile['profile_id']} has no {row['code']}")
        items[0]["rate"] = value
    return profile


def _quotes(inputs: EffectiveInputs) -> list[dict[str, Any]]:
    fact, rows = _list(inputs, "quotes")
    _members(fact, rows, ("quote_id", "profile_id", "validity", "total_amount"))
    quotes = []
    for row in rows:
        assert fact is not None
        qid = row["quote_id"]

        def value(name: str, raw: Any) -> dict[str, Any]:
            return {"value": raw, "basis": fact.basis.value, "source": fact.source.value,  # type: ignore[union-attr]
                    "ref": {"kind": "quote", "id": qid, "path": f"/{name}"}, "supporting_inputs": [],
                    "assumption_kind": fact.assumption_kind, "rationale": fact.rationale,  # type: ignore[union-attr]
                    "evidence_ids": list(fact.evidence_ids)}  # type: ignore[union-attr]

        transit = row.get("quoted_transit_hours")
        quotes.append({"ref": {"kind": "quote", "id": qid, "path": None}, "basis": fact.basis.value,
                       "source": fact.source.value, "quote_id": qid, "profile_id": row["profile_id"],
                       "validity": value("validity", row["validity"]), "total_amount": value("total_amount", row["total_amount"]),
                       "quoted_transit_hours": None if transit is None else value("quoted_transit_hours", transit)})
    return quotes


def _json(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v.model_dump(mode="json") if isinstance(v, InputValue) else v for k, v in data.items()}


# --- Arrival, inventory, supply options ---------------------------------------------------------------------------


def direct_arrival(inputs: EffectiveInputs, derived: Mapping[str, "TracedValue[Any]"],
                   derived_pointer: str) -> "InputValue[Any] | None":
    """`new_arrival_day` as a direct input, or, when derived, as the run output of its SEN-DER-01 entry (FR-SEN-11)."""
    fact = inputs.get("new_arrival_day")
    if fact is None:
        return None
    if fact.extraction_method != ExtractionMethod.DERIVED:
        return fact_input(fact)
    value = derived.get("new_arrival_day")
    if value is None or value.trace_id != trace_id_for(derived_pointer):
        raise RunInputsInvalid("a derived arrival is read through its SEN-DER-01 output, which is missing")
    return InputValue(value=value.value, basis=Basis.DERIVED, source=value.source,
                      ref=InputRef(kind="run_output", id=value.trace_id, path=derived_pointer),
                      supporting_inputs=list(value.supporting_inputs), assumption_kind=None, rationale=None, evidence_ids=[])


def scheduled_receipts(inputs: EffectiveInputs) -> list[ClockReceipt]:
    fact = _require(inputs, "scheduled_receipts")
    if not isinstance(fact.value, list):
        raise RunInputsInvalid("scheduled_receipts must be a list, possibly empty")
    _members(fact, fact.value, ("day", "quantity"))
    with _invalid("scheduled_receipts"):
        return [ClockReceipt(day=fact_input(fact, f"/{i}/day", r["day"]),
                             quantity=fact_input(fact, f"/{i}/quantity", r["quantity"]))
                for i, r in enumerate(fact.value)]  # type: ignore[index]


def supply_options(inputs: EffectiveInputs, route_plan: bool) -> tuple["InputValue[Any]", list[SupplyOption]]:
    """The declared option list (D4) and one record per option (D1)."""
    fact, raw = _list(inputs, "candidate_options")
    if fact is None:
        if not route_plan:
            raise RunInputsInvalid("without a route plan the supply options must be declared, an empty list included (D4)")
        return default_input("candidate_options", []), []
    _members(fact, raw, ("option_id",))
    with _invalid("candidate_options"):
        options = [SupplyOption.model_validate({**_member(fact, i), **option}) for i, option in enumerate(raw)]
    listed = InputValue(value=[o.option_id for o in options], basis=fact.basis, source=fact.source,
                        ref=InputRef(kind="fact", id=fact.fact_id, path=None), supporting_inputs=[],
                        assumption_kind=fact.assumption_kind, rationale=fact.rationale, evidence_ids=list(fact.evidence_ids))
    return listed, options


# --- Compliance ------------------------------------------------------------------------------------------------------


def compliance_request(
    inputs: EffectiveInputs, data: ReferenceData, request: TtceRequest | None, transport: TtceResult | None,
    transport_sources: Mapping[tuple[str, str], Source], rule_pack: RulePackConfig, options: Sequence[SupplyOption],
) -> ComplianceRequest:
    """Every candidate's compliance subject (contracts §7.3): transport alternatives and supply options (D1)."""
    shipment = _shipment(inputs, data)
    season = inputs.get("season")
    overrides_fact, overrides = _list(inputs, "ambient_overrides")
    _members(overrides_fact, overrides, ("element_id", "min_c", "max_c"))
    excursions_fact, excursions = _list(inputs, "temperature_excursions")
    _members(excursions_fact, excursions, ())
    climate = {(c.season, c.element_id): c for c in data.climate_profiles}

    def flag(name: str) -> "InputValue[Any]":
        return default_input(f"shipment/{name}", "unknown") if shipment is None else record_input(
            shipment, f"/{name}", getattr(shipment, name))

    def ambient(segment_id: str) -> tuple["InputValue[Any]", "InputValue[Any]"]:
        for i, row in enumerate(overrides):
            if isinstance(row, Mapping) and row.get("element_id") == segment_id:
                return (fact_input(overrides_fact, f"/{i}/min_c", row["min_c"]),  # type: ignore[arg-type]
                        fact_input(overrides_fact, f"/{i}/max_c", row["max_c"]))  # type: ignore[arg-type]
        profile = None if season is None else climate.get((season.value, segment_id))  # type: ignore[arg-type]
        if profile is None:
            return default_input("expected_ambient_min_c", "unknown"), default_input("expected_ambient_max_c", "unknown")
        return record_input(profile, "/min_c", profile.min_c), record_input(profile, "/max_c", profile.max_c)

    if excursions_fact is None and request is not None:
        raise RunInputsInvalid("temperature_excursions must be declared, an empty list included: GDP-TEMP-02 reads "
                               "nothing else, so \"none\" must be a citable fact (D-E2 fails closed)")

    def declared(profile_id: str) -> "InputValue[Any]":
        assert excursions_fact is not None
        mine = [{k: v for k, v in e.items() if k != "profile_id"} for e in excursions
                if isinstance(e, Mapping) and e.get("profile_id") in (None, profile_id)]
        return fact_input(excursions_fact, None, mine)  # the excursions that apply to this alternative

    tcus = {t.tcu_id: t for t in data.tcus}
    carriers = {c.carrier_id: c for c in data.carriers}
    nodes = {n.node_id: n for n in data.node_authorizations}
    subjects = []
    for profile in (request.route_profiles if request is not None else []):
        assert transport is not None
        estimate = transport.alternatives[profile.profile_id]
        legs = []
        for index, leg in enumerate(profile.legs, start=1):
            low, high = ambient(leg.segment_id)
            legs.append({
                "leg_index": index,
                "tcu": None if leg.tcu_id is None or leg.tcu_id not in tcus else tcus[leg.tcu_id].model_dump(mode="json"),
                "carrier": carriers[leg.carrier_id].model_dump(mode="json") if leg.carrier_id in carriers else None,
                "arrival_node": nodes[leg.to_node].model_dump(mode="json") if leg.to_node in nodes else None,
                "handling_hours": leg.arrival_handling_hours.model_dump(mode="json"),
                "expected_ambient_min_c": low.model_dump(mode="json"), "expected_ambient_max_c": high.model_dump(mode="json"),
            })
        used = list(dict.fromkeys(leg.tcu_id for leg in profile.legs if leg.tcu_id))
        if estimate.tcu_usage:
            usage = {tcu: estimate.tcu_usage[tcu].model_dump(mode="json") for tcu in used}
        else:  # never estimated (excluded): its TCU usage is not applicable, caused by the exclusion
            cause = list(estimate.arrival_day.supporting_inputs)
            source = propagate_source(transport_sources[(c.ref.kind, c.ref.id)] for c in cause if c.ref.kind != "config")
            usage = {tcu: placeholder_from(cause, source=source, unit="hours").model_dump(mode="json") for tcu in used}
        subjects.append({
            "candidate_id": profile.profile_id, "route_profile": profile.model_dump(mode="json"), "legs": legs,
            "tcu_usage": usage, "excursions": declared(profile.profile_id).model_dump(mode="json"),
            "shipment_released": flag("released").model_dump(mode="json"),
            "shipment_batch_traceable": flag("batch_traceable").model_dump(mode="json"),
        })
    payload = {
        "regulatory_profile": fact_input(_require(inputs, "regulatory_profile")).model_dump(mode="json"),
        "rule_pack_config": rule_pack.model_dump(mode="json"), "candidates": subjects,
        "supply_options": [o.model_dump(mode="json") for o in options]}
    with _invalid("the compliance inputs (temperature_excursions, ambient_overrides, or regulatory_profile)"):
        return ComplianceRequest.model_validate(payload)


def rule_pack_selection(rule_pack: RulePackConfig) -> list[RulePackSelection]:
    return [RulePackSelection(rule_pack_id=rule_pack.rule_pack_id, rule_pack_version=rule_pack.rule_pack_version)]


def with_dataset(versions: VersionSet, data: ReferenceData) -> VersionSet:
    """The run's versions record the dataset it read."""
    return changed(versions, dataset_version=data.dataset_version)
