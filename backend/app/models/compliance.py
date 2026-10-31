"""Compliance Engine contracts (AGENT_CONTRACTS.md §7.3, §7.4, §8.3; C-09, G-1, D1, D2).

Transport alternatives are `ComplianceSubject`s; supply options are their own
`SupplyOption` records (`app.models.supply`, owner decisions D1 and D2, 2026-11-01).
Following the TTCE request design (owner-confirmed, batch 7B-4), reference
records (the route profile, TCUs, carriers, nodes) carry one record-level
`ref`, `basis`, and `source`, and their plain fields are read by path; values a
user can set (handling hours, expected ambient, declared excursions, the
shipment flags, the regulatory profile) are `InputValue`s. TCU usage hours are
the TTCE's `TracedValue`s (TT-10), traced or placeholders.

`rule_pack_version` identifies the rules and `rule_set_version` the thresholds;
both are recorded (C-09). Rule results are keyed by rule ID (L-1).
"""

from typing import Annotated, Literal, Self

from pydantic import Field, Strict, model_validator

from app.models.common import ContractModel, Hours, Key, RegulatoryProfile, Source, TemperatureC
from app.models.provenance import InputValue, TracedValue, reject_workflow_source
from app.models.supply import Excursion, SupplyOption
from app.models.ttce_request import RouteProfile, _Record

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]


class RulePackApplicability(ContractModel):
    regulatory_profiles: Annotated[list[RegulatoryProfile], Field(min_length=1)]


class RulePackThresholds(ContractModel):
    product_min_c: TemperatureC
    product_max_c: TemperatureC
    freezing_max_c: TemperatureC


class RulePackConfig(ContractModel):
    """The versioned rule-pack config file (P-28: JSON), as loaded by the orchestrator."""

    rule_pack_id: Key
    rule_pack_version: Key
    rule_set_version: Key
    applicability: RulePackApplicability
    rules: Annotated[list[Key], Field(min_length=1)]
    thresholds: RulePackThresholds


class Tcu(_Record):
    tcu_id: Key
    product_min_c: TemperatureC | None  # None: unknown, so the rules that need it fail insufficient_data
    product_max_c: TemperatureC | None
    ambient_min_c: TemperatureC | None
    ambient_max_c: TemperatureC | None
    validated_duration_hours: Hours | None
    monitoring: bool | None


class Carrier(_Record):
    carrier_id: Key
    qualified: bool | None  # the dataset flag (C-03)


class Node(_Record):
    node_id: Key
    gdp_authorized: bool | None


class SubjectLeg(ContractModel):
    leg_index: Annotated[int, Strict(), Field(ge=1)]  # P-19
    tcu: Tcu | None  # None: the route profile gives the leg no TCU
    carrier: Carrier | None
    arrival_node: Node | None
    handling_hours: InputValue[Hours]
    expected_ambient_min_c: InputValue[TemperatureC]  # the season's climate profile or a user override; may be "unknown"
    expected_ambient_max_c: InputValue[TemperatureC]


class ComplianceSubject(ContractModel):
    """A transport alternative: its route profile, legs, TCU usage, declared excursions, and shipment flags."""

    candidate_id: Key
    route_profile: RouteProfile
    legs: list[SubjectLeg]
    tcu_usage: dict[Key, TracedValue[Hours]]  # TT-10 per TCU used: traced (possibly unknown) or a placeholder
    excursions: InputValue[list[Excursion]]  # declared product-temperature excursions; may be an empty list
    shipment_released: InputValue[bool]  # may be "unknown"
    shipment_batch_traceable: InputValue[bool]  # may be "unknown"

    @model_validator(mode="after")
    def _matches_its_route(self) -> Self:
        profile = self.route_profile
        if self.candidate_id != profile.profile_id:
            raise ValueError("a transport subject's candidate ID is its profile ID (P-26)")
        if [leg.leg_index for leg in self.legs] != list(range(1, len(profile.legs) + 1)):
            raise ValueError("the subject has one leg per route-profile leg, numbered 1, 2, … (P-19)")
        for leg, route_leg in zip(self.legs, profile.legs, strict=True):
            if (None if leg.tcu is None else leg.tcu.tcu_id) != route_leg.tcu_id:
                raise ValueError(f"leg {leg.leg_index}'s TCU is the one its route profile names")
            if leg.carrier is not None and leg.carrier.carrier_id != route_leg.carrier_id:
                raise ValueError(f"leg {leg.leg_index}'s carrier is the one its route profile names")
            if leg.arrival_node is not None and leg.arrival_node.node_id != route_leg.to_node:
                raise ValueError(f"leg {leg.leg_index}'s arrival node is the one its route profile names")
        used = {leg.tcu.tcu_id for leg in self.legs if leg.tcu is not None}
        if set(self.tcu_usage) != used:
            raise ValueError("TCU usage lists exactly the TCUs the legs use")
        if self.excursions.value == "unknown":
            raise ValueError("declared excursions are a list, possibly empty, never unknown")
        return self


class ComplianceRequest(ContractModel):
    regulatory_profile: InputValue[RegulatoryProfile]
    rule_pack_config: RulePackConfig
    candidates: list[ComplianceSubject]  # every transport candidate, ranked or not
    supply_options: list[SupplyOption]  # every supply-option candidate (D1); its candidate ID is its option ID

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.regulatory_profile.value == "unknown":
            raise ValueError("the regulatory profile must be known to select a rule pack")
        ids = [subject.candidate_id for subject in self.candidates] + [o.option_id for o in self.supply_options]
        if len(ids) != len(set(ids)):
            raise ValueError("candidate IDs are unique (CID-1)")
        return self


class RuleResult(ContractModel):
    rule_id: Key
    passed: bool
    reason: NonBlank  # "met: …", "not_met: …", or "insufficient_data: …" (FR-GDP-04)


class ComplianceResult(ContractModel):
    candidate_id: Key
    rule_results: dict[Key, RuleResult]  # every rule of the selected pack, keyed by rule ID; each a GDP trace entry
    compliant: bool  # CMP-AGG-01
    compliance_status: Literal["compliant", "non_compliant"]
    rule_pack_id: Key
    rule_pack_version: Key
    rule_set_version: Key
    source: Source

    @model_validator(mode="after")
    def _check(self) -> Self:
        reject_workflow_source(self.source)
        if any(key != result.rule_id for key, result in self.rule_results.items()):
            raise ValueError("rule results are keyed by rule ID")
        if not self.rule_results:
            raise ValueError("every rule of the pack has a result (FR-GDP-02)")
        if self.compliant != all(result.passed for result in self.rule_results.values()):
            raise ValueError("compliant exactly when every rule passes (FR-GDP-03, CMP-AGG-01)")
        if (self.compliance_status == "compliant") != self.compliant:
            raise ValueError("compliance_status mirrors compliant")
        for result in self.rule_results.values():
            if result.passed != result.reason.startswith("met"):
                raise ValueError("a passing rule's reason starts 'met'; a failing one 'not_met' or 'insufficient_data'")
        return self
