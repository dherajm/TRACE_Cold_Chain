"""Compliance trace mapper (FR-TRC-01, FR-TRC-02; GDP-* with the pack's `rule_pack_version`, CMP-AGG-01; C-09, G-1).

Each GDP rule result lists the data its rule reads on the code path taken
(spec §7.1), for a transport subject:

- TEMP-01: each leg's TCU link, the TCU's validated product range, and the
  product-range thresholds;
- TEMP-02: the declared excursions and the freezing threshold;
- TEMP-03: each leg's TCU link and each TCU's monitoring flag;
- TEMP-04: each leg's TCU link, the TCU's validated ambient range, the leg's
  expected ambient (when the TCU's range is known), the declared excursions, and
  the product-range thresholds;
- PARTNER-01: each leg's carrier link and the carrier's qualification;
- PARTNER-02: each leg's handling hours and, where they are above 0, its
  arrival-node link and the node's GDP authorization;
- TRANSIT-01: the TCU usage hours (TT-10, read as run outputs, or a
  placeholder's cause) and, when all are known, each leg's TCU link and each
  TCU's validated duration;
- STATUS-01 and TRACE-01: the shipment's release and traceability flags.

A rule on an alternative with no legs reads the route profile's empty leg list.

For a supply option (D1, D2), each rule reads its own record by path under
`/compliance`: the TCU (or the null TCU) and the fields its rule checks, the
expected ambient when the TCU's ambient range is known, the excursions, the
carrier and, for alternate_supplier and expedite, the supplier (PARTNER-01), the
transferring site of a stock transfer and the receiving site (PARTNER-02), the
declared TCU usage hours and, when known, the TCU's validated duration
(TRANSIT-01), and the release and traceability flags.
Thresholds are `config` inputs identified by the pack's `rule_set_version` (C-09),
each with its path and the exact value read; config is excluded from source
propagation. CMP-AGG-01 reads every rule result and the regulatory profile that
makes them applicable.

Threshold basis (owner decision 2026-10-31): the thresholds of `gdp_cold_chain_demo`
v2 are illustrative model assumptions, not verified regulatory requirements, so
their basis is `assumption`. This is not a convention: another pack's thresholds
are refused until the owner approves a basis for them.
"""

from typing import Any

from app.compliance.framework import _ComplianceResult
from app.compliance.gdp_rules import (
    GDP_PARTNER_01,
    GDP_PARTNER_02,
    GDP_STATUS_01,
    GDP_TEMP_01,
    GDP_TEMP_02,
    GDP_TEMP_03,
    GDP_TEMP_04,
    GDP_TRACE_01,
    GDP_TRANSIT_01,
)
from app.compliance.rules import CMP_AGG_01, COMPLIANCE_ENGINE_VERSION
from app.models.common import Basis, OptionType, json_pointer
from app.models.compliance import ComplianceRequest, ComplianceSubject
from app.models.supply import SupplyOption
from app.models.provenance import InputRef, SupportingInput
from app.models.traces import Inputs, TraceDraft, trace_id_for


class ComplianceTraceError(ValueError):
    """A trace cannot be built faithfully: a TCU usage that names no TTCE output, or unapproved thresholds."""


# Owner-approved threshold bases, per (rule_pack_id, rule_pack_version); nothing else is assumed.
THRESHOLD_BASIS = {("gdp_cold_chain_demo", "v2"): Basis.ASSUMPTION}


def thresholds(inputs: Inputs, request: ComplianceRequest, *names: str) -> Inputs:
    config = request.rule_pack_config
    basis = THRESHOLD_BASIS.get((config.rule_pack_id, config.rule_pack_version))
    if basis is None:
        raise ComplianceTraceError(
            f"no basis is approved for the thresholds of rule pack {config.rule_pack_id} {config.rule_pack_version}")
    for name in names:
        inputs.add(SupportingInput(
            ref=InputRef(kind="config", id=config.rule_set_version, path=json_pointer("thresholds", name)),
            basis=basis, value=getattr(config.thresholds, name), rule_ids=[inputs.rule]))
    return inputs


def tcu_usage_reads(inputs: Inputs, subject: ComplianceSubject, ttce_prefix: str) -> bool:
    """Read every TCU usage value; return whether all are known."""
    known = True
    for tcu_id, usage in subject.tcu_usage.items():
        if usage.trace_id is not None:
            pointer = ttce_prefix + json_pointer("alternatives", subject.candidate_id, "tcu_usage", tcu_id)
            if usage.trace_id != trace_id_for(pointer):
                raise ComplianceTraceError(f"{subject.candidate_id}: TCU usage of {tcu_id} does not repeat {pointer}")
            inputs.output(pointer, usage.value, usage.basis)
        else:
            inputs.extend(usage.supporting_inputs)  # a placeholder is read through its cause
        known = known and usage.value is not None
    return known


def rule_inputs(rule: str, request: ComplianceRequest, subject: ComplianceSubject, ttce_prefix: str) -> Inputs:
    profile = subject.route_profile
    inputs = Inputs(rule)
    if rule == GDP_STATUS_01:
        return inputs.value(subject.shipment_released)
    if rule == GDP_TRACE_01:
        return inputs.value(subject.shipment_batch_traceable)
    if rule == GDP_TEMP_02:
        return thresholds(inputs.value(subject.excursions), request, "freezing_max_c")
    if not subject.legs:
        return inputs.field(profile, "legs")
    for position, leg in enumerate(subject.legs):
        if rule in (GDP_TEMP_01, GDP_TEMP_03, GDP_TEMP_04):
            inputs.field(profile, "legs", position, "tcu_id")
            tcu = leg.tcu
            if tcu is None:
                continue
            if rule == GDP_TEMP_01:
                inputs.field(tcu, "product_min_c").field(tcu, "product_max_c")
            elif rule == GDP_TEMP_03:
                inputs.field(tcu, "monitoring")
            else:
                inputs.field(tcu, "ambient_min_c").field(tcu, "ambient_max_c")
                if tcu.ambient_min_c is not None and tcu.ambient_max_c is not None:
                    inputs.value(leg.expected_ambient_min_c).value(leg.expected_ambient_max_c)
        elif rule == GDP_PARTNER_01:
            inputs.field(profile, "legs", position, "carrier_id")
            if leg.carrier is not None:
                inputs.field(leg.carrier, "qualified")
        elif rule == GDP_PARTNER_02:
            inputs.value(leg.handling_hours)
            if leg.handling_hours.value != "unknown" and leg.handling_hours.value > 0:  # type: ignore[operator]
                inputs.field(profile, "legs", position, "to_node")
                if leg.arrival_node is not None:
                    inputs.field(leg.arrival_node, "gdp_authorized")
    if rule == GDP_TEMP_01:
        thresholds(inputs, request, "product_min_c", "product_max_c")
    elif rule == GDP_TEMP_04:
        thresholds(inputs.value(subject.excursions), request, "product_min_c", "product_max_c")
    elif rule == GDP_TRANSIT_01:
        if tcu_usage_reads(inputs, subject, ttce_prefix):
            for position, leg in enumerate(subject.legs):
                inputs.field(profile, "legs", position, "tcu_id")
                if leg.tcu is not None:
                    inputs.field(leg.tcu, "validated_duration_hours")
    return inputs


def _nested(inputs: Inputs, option: SupplyOption, name: str, *fields: str) -> Inputs:
    """Read `/compliance/<name>/<field>` for each field, or `/compliance/<name>` itself when it is null."""
    if getattr(option.compliance, name) is None:
        return inputs.field(option, "compliance", name)
    for field in fields:
        inputs.field(option, "compliance", name, field)
    return inputs


def supply_rule_inputs(rule: str, request: ComplianceRequest, option: SupplyOption) -> Inputs:
    """What each rule reads from a supply option's record (D1, D2)."""
    data, inputs = option.compliance, Inputs(rule)
    if rule == GDP_STATUS_01:
        return inputs.field(option, "compliance", "released")
    if rule == GDP_TRACE_01:
        return inputs.field(option, "compliance", "batch_traceable")
    if rule == GDP_TEMP_02:
        return thresholds(inputs.field(option, "compliance", "excursions"), request, "freezing_max_c")
    if rule == GDP_TEMP_01:
        return thresholds(_nested(inputs, option, "tcu", "product_min_c", "product_max_c"), request,
                          "product_min_c", "product_max_c")
    if rule == GDP_TEMP_03:
        return _nested(inputs, option, "tcu", "monitoring")
    if rule == GDP_TEMP_04:
        _nested(inputs, option, "tcu", "ambient_min_c", "ambient_max_c")
        if data.tcu is not None and data.tcu.ambient_min_c is not None and data.tcu.ambient_max_c is not None:
            inputs.field(option, "compliance", "expected_ambient_min_c").field(option, "compliance", "expected_ambient_max_c")
        return thresholds(inputs.field(option, "compliance", "excursions"), request, "product_min_c", "product_max_c")
    if rule == GDP_PARTNER_01:
        _nested(inputs, option, "carrier", "qualified")
        if option.option_type != OptionType.STOCK_TRANSFER:
            _nested(inputs, option, "supplier", "qualified")
        return inputs
    if rule == GDP_PARTNER_02:
        if option.option_type == OptionType.STOCK_TRANSFER:
            _nested(inputs, option, "source_site", "gdp_authorized")
        return _nested(inputs, option, "receiving_site", "gdp_authorized")
    if rule == GDP_TRANSIT_01:
        inputs.field(option, "compliance", "declared_tcu_usage_hours")
        if data.declared_tcu_usage_hours is not None:
            _nested(inputs, option, "tcu", "validated_duration_hours")
        return inputs
    raise ComplianceTraceError(f"rule {rule} has no supply-option reads")


def compliance_trace_drafts(
    request: ComplianceRequest, results: tuple[_ComplianceResult, ...], *, prefix: str, ttce_prefix: str,
) -> list[TraceDraft]:
    """Drafts for every rule result and the aggregate of every candidate, in candidate-ID order."""
    subjects = {subject.candidate_id: subject for subject in request.candidates}
    options = {option.option_id: option for option in request.supply_options}
    version = request.rule_pack_config.rule_pack_version
    drafts: list[TraceDraft] = []
    for result in results:
        cid = result.candidate_id
        aggregate = Inputs(CMP_AGG_01).value(request.regulatory_profile)
        for rule_result in result.rule_results:
            pointer = prefix + json_pointer(cid, "rule_results", rule_result.rule_id)
            inputs = (supply_rule_inputs(rule_result.rule_id, request, options[cid]) if cid in options
                      else rule_inputs(rule_result.rule_id, request, subjects[cid], ttce_prefix))
            drafts.append(TraceDraft(output_ref=pointer, rule_id=rule_result.rule_id, rule_version=version,
                                     inputs=inputs.items(), intermediate_values={"rule_set_version": result.rule_set_version}))
            value: Any = {"passed": rule_result.passed, "reason": rule_result.reason}
            aggregate.output(pointer, value)
        drafts.append(TraceDraft(
            output_ref=prefix + json_pointer(result.candidate_id, "compliant"), rule_id=CMP_AGG_01,
            rule_version=COMPLIANCE_ENGINE_VERSION, inputs=aggregate.items(),
            intermediate_values={"failing_rules": [r.rule_id for r in result.rule_results if not r.passed]}))
    return drafts
