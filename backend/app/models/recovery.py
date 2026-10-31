"""Recovery Planner contracts (AGENT_CONTRACTS.md §6.3 to §6.5, §8.3; owner decisions 2026-10-31: L-1, R-1, T-4b, SUP-1).

Transport candidates only. Supply options wait on P-25 and C-05 (their
compliance attributes and their reference kind), so `PlannerRequest` has no
supply options yet and a `PlannerResult` refuses a supply-option candidate (SUP-1).

A candidate's arrival day, cost, and `resulting_*` values are aliases of the
TTCE and Clock values they repeat, or placeholders when the candidate cannot be
evaluated. Its ranking keys are traced by REC-RANK-01 to REC-RANK-06 and its rank,
null included, by REC-RANK-07. Scheduled receipts are `ClockReceipt`s, so each
day and quantity has its own reference (C-10).
"""

from typing import Annotated, Any, Literal, Self

from pydantic import Field, Strict, model_validator

from app.models.common import CandidateKind, ContractModel, CurrencyCode, Day, InventoryUnits, Key, Money, Source
from app.models.inventory import ClockReceipt, InventoryImpact, UnknownInventoryImpact
from app.models.provenance import InputValue, TracedValue, permitted_null_meanings, reject_workflow_source
from app.models.transport import TransportEstimate

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]
NOT_COMPARABLE_NOTE = "costs not comparable: multiple currencies; no conversion in MVP"

EventDay = Annotated[TracedValue[Day], permitted_null_meanings("does_not_occur", "empty_horizon", "not_applicable")]


class PlannerRequest(ContractModel):
    baseline_arrival: TracedValue[Day]  # the current plan's A; unknown makes supply options not evaluable
    opening_inventory: InputValue[InventoryUnits]
    daily_demand: InputValue[InventoryUnits]
    safety_stock: InputValue[InventoryUnits]
    scheduled_receipts: list[ClockReceipt]  # may be empty
    transport_estimates: list[TransportEstimate]  # from the TTCE

    @model_validator(mode="after")
    def _check(self) -> Self:
        for name in ("opening_inventory", "daily_demand", "safety_stock"):
            if getattr(self, name).value == "unknown":
                raise ValueError(f"{name} must be known when it reaches the Planner")
        ids = [estimate.profile_id for estimate in self.transport_estimates]
        if len(ids) != len(set(ids)):
            raise ValueError("transport estimates have unique profile IDs (CID-1)")
        return self


class CostComparability(ContractModel):
    comparable: bool
    currencies: list[CurrencyCode]  # of the known costs among ranked candidates, code-point order
    note: NonBlank | None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.currencies != sorted(set(self.currencies)):
            raise ValueError("currencies are unique and in code-point order")
        if self.comparable != (len(self.currencies) <= 1):
            raise ValueError("costs are comparable exactly when they share at most one currency (spec §9.4)")
        if (self.note is None) != self.comparable or (self.note is not None and self.note != NOT_COMPARABLE_NOTE):
            raise ValueError("the not-comparable note is given exactly when costs are not comparable")
        return self


class RankingKeys(ContractModel):
    k1_prevents_stockout: bool
    k2_maintains_safety_stock: bool
    k3_total_unmet: InventoryUnits
    k4_arrival_day: Day
    k5_cost: Annotated[int, Strict(), Field(ge=0)] | Literal["unknown"]
    k6_candidate_id: Key


class TransportRef(ContractModel):
    profile_id: Key


class CandidateEvaluation(ContractModel):
    candidate_id: Key
    candidate_kind: CandidateKind
    source_ref: TransportRef
    is_current_plan: bool
    evaluable: bool
    not_ranked_reason: NonBlank | None  # non-null exactly when not evaluable
    arrival_day: Annotated[TracedValue[Day], permitted_null_meanings("not_applicable")]
    inventory_impact: InventoryImpact | UnknownInventoryImpact
    prevents_stockout: bool | None
    maintains_safety_stock: bool | None
    resulting_breach_day: EventDay
    resulting_stockout_day: EventDay
    resulting_total_unmet_demand: Annotated[TracedValue[InventoryUnits], permitted_null_meanings("not_applicable")]
    cost: Annotated[TracedValue[Money], permitted_null_meanings("not_applicable")]
    ranking_key_values: RankingKeys | None
    rank: Annotated[int, Strict(), Field(ge=1)] | None  # REC-RANK-07 traces it, null included (R-1)
    source: Source

    @model_validator(mode="after")
    def _check(self) -> Self:
        reject_workflow_source(self.source)
        if self.candidate_kind != CandidateKind.TRANSPORT_ALTERNATIVE:
            raise ValueError("supply-option candidates wait on P-25 and C-05 (SUP-1)")
        if self.source_ref.profile_id != self.candidate_id:
            raise ValueError("a transport candidate's ID is its profile ID (P-26)")
        evaluable = self.evaluable
        if ((self.not_ranked_reason is None) != evaluable or (self.ranking_key_values is not None) != evaluable
                or (self.rank is not None) != evaluable or isinstance(self.inventory_impact, InventoryImpact) != evaluable
                or (self.prevents_stockout is not None) != evaluable or (self.maintains_safety_stock is not None) != evaluable):
            raise ValueError("an evaluable candidate has an impact, flags, ranking keys, and a rank; another has none")
        if isinstance(self.inventory_impact, InventoryImpact):
            impact = self.inventory_impact
            pairs: list[tuple[Any, Any]] = [
                (self.resulting_breach_day, impact.breach_day), (self.resulting_stockout_day, impact.stockout_day),
                (self.resulting_total_unmet_demand, impact.total_unmet_demand),
                (self.prevents_stockout, impact.prevents_stockout),
                (self.maintains_safety_stock, impact.maintains_safety_stock)]
            if any(alias != target for alias, target in pairs):
                raise ValueError("a candidate's resulting values repeat its inventory impact exactly (aliases)")
        keys = self.ranking_key_values
        if keys is not None:
            cost = self.cost.value
            if (keys.k1_prevents_stockout, keys.k2_maintains_safety_stock, keys.k3_total_unmet, keys.k4_arrival_day,
                    keys.k6_candidate_id) != (self.prevents_stockout, self.maintains_safety_stock,
                                              self.resulting_total_unmet_demand.value, self.arrival_day.value,
                                              self.candidate_id):
                raise ValueError("ranking keys repeat the candidate's values")
            if keys.k5_cost != "unknown" and (cost is None or keys.k5_cost != cost.amount_minor):
                raise ValueError("a known cost key is the candidate's cost")
        return self


class PlannerResult(ContractModel):
    status: Literal["candidates_present", "no_candidates"]
    candidates: dict[Key, CandidateEvaluation]
    cost_comparability: CostComparability  # REC-RANK-05

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.status == "no_candidates") != (not self.candidates):
            raise ValueError("no_candidates exactly when there are no candidates")
        if any(key != candidate.candidate_id for key, candidate in self.candidates.items()):
            raise ValueError("candidates are keyed by candidate ID (L-1)")
        ranks = sorted(c.rank for c in self.candidates.values() if c.rank is not None)
        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError("the ranks of evaluable candidates are exactly 1..n")
        for candidate in self.candidates.values():
            keys = candidate.ranking_key_values
            if keys is not None and not self.cost_comparability.comparable and keys.k5_cost != "unknown":
                raise ValueError("costs that are not comparable rank as unknown (spec §9.4)")
        return self
