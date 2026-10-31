"""TTCE contract outputs (AGENT_CONTRACTS.md §4.4, §8.3; owner decisions 2026-10-31: L-1, T-4c, Q-1, S-1).

Collections whose membership depends on the inputs are keyed by ID (alternatives,
unavailable modes, TCU usage, adjustments by rule then cause); legs and cost
items are arrays (a leg's 1-based `leg_index` is its array position + 1, P-19).
Every `TracedValue` is traced (its trace entry produces its position), an
alias, an echo, or a placeholder (contracts §8.3). The trace lives in `Run.trace`.

P-22 is not decided: for unknown transit the kernel keeps the legs completed
before the point of unknown and adds nothing for the legs never reached.
"""

from typing import Annotated, Any, Literal, Self

from pydantic import Field, Strict, model_validator

from app.models.common import (
    ChargeBasis,
    ContractModel,
    CostCategory,
    CurrencyCode,
    Day,
    EstimateStatus,
    Hours,
    Key,
    LegMode,
    ModeClass,
    Money,
    Source,
    UtcTimestamp,
)
from app.models.provenance import InputValue, TracedValue, permitted_null_meanings, reject_workflow_source

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]
Count = Annotated[int, Strict(), Field(ge=0)]
StepRule = Literal["TT-01", "TT-02", "TT-03", "TT-05", "TT-06"]
STEP_ORDER: tuple[StepRule, ...] = ("TT-01", "TT-02", "TT-03", "TT-05", "TT-06")  # walk order within a leg
SINGLE_STEPS = ("TT-02", "TT-03", "TT-06")  # at most one each: two active causes make transit unknown

NotApplicable = permitted_null_meanings("not_applicable")
NeverNull = permitted_null_meanings()


class Adjustment(ContractModel):
    """One wait or delay on a leg (T-4c): keyed by rule, then by its cause."""

    sequence: Count  # 0-based application order within the leg
    element_id: Key
    disruption_id: Key | None  # null exactly for TT-03
    condition_code: Key | None  # non-null exactly for TT-03
    hours: Annotated[TracedValue[Hours], NeverNull]

    @model_validator(mode="after")
    def _one_cause(self) -> Self:
        if (self.disruption_id is None) == (self.condition_code is None):
            raise ValueError("an adjustment has a disruption_id or (for TT-03) a condition_code, not both")
        return self


class LegTimeline(ContractModel):
    leg_index: Annotated[int, Strict(), Field(ge=1)]  # P-19
    from_node: Key
    to_node: Key
    segment_id: Key
    mode: LegMode
    carrier_id: Key
    tcu_id: Key | None
    adjustments: dict[StepRule, dict[Key, Adjustment]]
    travel_hours: Annotated[TracedValue[Hours], NeverNull]  # TT-00 when derived; otherwise an echo
    travel_derived_by_tt00: bool
    handling_hours: Hours  # intermediate value of the TT-07 entry
    start_hour: Hours  # intermediate value of the TT-07 entry
    end_hour: Annotated[TracedValue[Hours], NeverNull]  # TT-07
    duration_hours: Hours  # intermediate value of the TT-07 entry

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.end_hour.value is not None and self.end_hour.value - self.start_hour != self.duration_hours:
            raise ValueError("duration_hours must be end_hour − start_hour")
        if self.travel_derived_by_tt00 == (self.travel_hours.trace_id is None):
            raise ValueError("travel_hours is traced (TT-00) exactly when derived; otherwise it echoes its input")
        ordered: list[tuple[int, int]] = []
        for rule, members in self.adjustments.items():
            if not members:
                raise ValueError(f"{rule} is listed without adjustments")
            if rule in SINGLE_STEPS and len(members) > 1:
                raise ValueError(f"{rule} holds at most one adjustment per leg")
            for cause, adjustment in members.items():
                expected = adjustment.element_id if rule == "TT-03" else adjustment.disruption_id
                if cause != expected or (rule == "TT-03") != (adjustment.condition_code is not None):
                    raise ValueError(f"{rule} adjustments are keyed by their cause")
                ordered.append((adjustment.sequence, STEP_ORDER.index(rule)))
        ordered.sort()
        if [sequence for sequence, _ in ordered] != list(range(len(ordered))):
            raise ValueError("adjustment sequences are exactly 0..n−1")
        if [step for _, step in ordered] != sorted(step for _, step in ordered):
            raise ValueError("adjustments follow the walk order TT-01, TT-02, TT-03, TT-05, TT-06")
        return self


class ChargeQuantities(ContractModel):
    pallets: Annotated[TracedValue[Count], NeverNull]  # TC-01
    gross_kg: Annotated[TracedValue[Count], NeverNull]
    containers: Annotated[TracedValue[Count], NeverNull]
    shipments: Annotated[TracedValue[Count], NeverNull]


class CostLine(ContractModel):
    code: Key
    category: CostCategory
    charge_basis: ChargeBasis
    condition: NonBlank
    leg_index: Annotated[int, Strict(), Field(ge=1)] | None  # null exactly for the change fee
    charge_quantity: TracedValue[Count] | None  # alias of a charge quantity; null exactly for pct_of
    rate: InputValue[Count]  # echo of its input
    applied: bool | None  # null when the condition cannot be evaluated
    not_applied_reason: NonBlank | None  # non-null exactly when applied is false
    amount: Annotated[TracedValue[Money], NotApplicable]  # TC-02; not_applicable when not applied
    source: Source

    @model_validator(mode="after")
    def _check(self) -> Self:
        reject_workflow_source(self.source)
        if (self.leg_index is None) != (self.category == CostCategory.CHANGE_FEE):
            raise ValueError("leg_index is null exactly for the change fee")
        if (self.charge_quantity is None) != (self.charge_basis == ChargeBasis.PCT_OF):
            raise ValueError("charge_quantity is null exactly for pct_of lines")
        if (self.not_applied_reason is not None) != (self.applied is False):
            raise ValueError("not_applied_reason is given exactly when the line is not applied")
        if (self.amount.null_meaning == "not_applicable") != (self.applied is False):
            raise ValueError("amount is not_applicable exactly when the line is not applied")
        return self


class CostBreakdown(ContractModel):
    currency: CurrencyCode | None  # null when applicable items use mixed currencies
    charge_quantities: ChargeQuantities | None  # null exactly when a quote replaced the cost
    items: list[CostLine]  # profile order; [] exactly when a quote replaced the cost
    total: Annotated[TracedValue[Money], NeverNull]  # TC-05, or TQ-01 with the quote's basis
    excluded_items: Annotated[list[NonBlank], Field(min_length=1)]  # spec §9.3, always listed
    quote_id: Key | None  # the quote whose total replaced the modelled cost (Q-1)

    @model_validator(mode="after")
    def _check(self) -> Self:
        replaced = self.quote_id is not None
        if replaced != (self.items == []) or replaced != (self.charge_quantities is None):
            raise ValueError("a quote that replaced the cost leaves no items and no charge quantities (Q-1)")
        if self.total.value is not None and self.total.value.currency != self.currency:
            raise ValueError("a known total is in the breakdown's currency")
        return self


class QuoteUsage(ContractModel):
    quote_id: Key
    outcome: Literal["used", "expired_not_used", "used_validity_unknown"]
    replaced: list[Literal["cost", "transit"]]
    note: NonBlank

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.replaced not in ([], ["cost"], ["cost", "transit"]):
            raise ValueError("a used quote replaces cost, and transit only in addition (Q-1)")
        if (self.replaced == []) != (self.outcome == "expired_not_used"):
            raise ValueError("only an expired quote replaces nothing (TQ-02)")
        return self


class NotModelledNote(ContractModel):
    rule_id: Literal["TT-03"]
    element_id: Key
    mode: LegMode
    condition_code: Key
    text: NonBlank


class UnavailableMode(ContractModel):
    mode_class: ModeClass
    reason: NonBlank


class TtceVersions(ContractModel):
    ttce_time_version: NonBlank
    ttce_cost_version: NonBlank
    ttce_quote_version: NonBlank  # V-1a


_NOT_ESTIMATED = (EstimateStatus.EXCLUDED, EstimateStatus.UNAVAILABLE)


class TransportEstimate(ContractModel):
    profile_id: Key
    mode_class: ModeClass
    is_current_plan: bool
    status: EstimateStatus
    status_reason: NonBlank | None  # null exactly when estimated
    legs: list[LegTimeline]
    total_transit_hours: Annotated[TracedValue[Hours], NotApplicable]  # TT-08, or TQ-01 when a quote gave transit
    arrival_day: Annotated[TracedValue[Day], NotApplicable]  # TT-09
    arrival_hour_offset: Annotated[TracedValue[Hours], NotApplicable]  # TT-09
    calendar_arrival_utc: UtcTimestamp | None  # display only; not computed by the kernel
    tcu_usage: dict[Key, Annotated[TracedValue[Hours], NeverNull]]  # TT-10, keyed by TCU
    cost: CostBreakdown | None  # null exactly when excluded or unavailable
    not_modelled_notes: list[NotModelledNote]
    quote_usage: QuoteUsage | None
    tt_rules_applied: bool
    source: Source  # record level: propagated over every value in the record

    def _values(self) -> list[TracedValue[Any]]:
        return [self.total_transit_hours, self.arrival_day, self.arrival_hour_offset]

    @model_validator(mode="after")
    def _check(self) -> Self:
        reject_workflow_source(self.source)
        if [leg.leg_index for leg in self.legs] != list(range(1, len(self.legs) + 1)):
            raise ValueError("legs[i].leg_index = i + 1 (P-19)")
        if (self.status_reason is None) != (self.status == EstimateStatus.ESTIMATED):
            raise ValueError("status_reason is null exactly when the status is estimated")
        not_estimated = self.status in _NOT_ESTIMATED
        if not_estimated != (self.cost is None):
            raise ValueError("cost is null exactly when the alternative is excluded or unavailable")
        if not_estimated:
            if self.legs or self.tcu_usage or self.quote_usage is not None:
                raise ValueError("an excluded or unavailable alternative has no legs, TCU usage, or quote usage")
            if any(value.null_meaning != "not_applicable" for value in self._values()):
                raise ValueError("an excluded or unavailable alternative's transit values are not applicable")
            return self
        transit_known = self.total_transit_hours.value is not None
        if (self.status == EstimateStatus.TRANSIT_UNKNOWN) == transit_known:
            raise ValueError("the status is transit_unknown exactly when transit is unknown")
        assert self.cost is not None
        cost_known = self.cost.total.value is not None
        if self.status == EstimateStatus.COST_UNKNOWN and cost_known:
            raise ValueError("a cost_unknown alternative has an unknown total")
        if self.status == EstimateStatus.ESTIMATED and not cost_known:
            raise ValueError("an estimated alternative has a known total")
        replaced = self.quote_usage.replaced if self.quote_usage is not None else []
        if ("cost" in replaced) != (self.cost.quote_id is not None) or (
                self.cost.quote_id is not None and self.quote_usage is not None
                and self.cost.quote_id != self.quote_usage.quote_id):
            raise ValueError("the cost is replaced exactly by the used quote (Q-1)")
        if ("transit" in replaced) == self.tt_rules_applied:
            raise ValueError("TT rules are applied exactly when no quote supplied transit (TQ-01)")
        if "transit" in replaced and self.legs:
            raise ValueError("a quote that supplied transit leaves no timed legs")
        for value in self._values():
            if value.null_meaning is not None:
                raise ValueError("only excluded or unavailable alternatives have not-applicable transit values")
        return self


class TtceResult(ContractModel):
    alternatives: dict[Key, TransportEstimate]
    unavailable_modes: dict[ModeClass, UnavailableMode]
    versions: TtceVersions

    @model_validator(mode="after")
    def _keys(self) -> Self:
        if any(key != estimate.profile_id for key, estimate in self.alternatives.items()):
            raise ValueError("alternatives are keyed by profile_id (L-1)")
        if any(key != mode.mode_class for key, mode in self.unavailable_modes.items()):
            raise ValueError("unavailable modes are keyed by mode class")
        return self
