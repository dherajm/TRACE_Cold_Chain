"""Supply options and their compliance data (AGENT_CONTRACTS.md §6.3, §7.3; FR-REC-01; owner decisions D1, D2, D4, 2026-11-01).

D1 (P-25 / C-05): each supply option is one record with one record-level `ref`,
`basis`, and `source`: a `fact` for a user-entered option, a `profile_parameter`
for an adapter option. No new reference kind is introduced. Its plain fields,
including the compliance block, are addressed by RFC 6901 paths into that
record, like the TTCE's records (batch 7B-4). The compliance block describes one
movement only (one carrier and one TCU); multi-leg supply moves are not modelled.
Any compliance value may be null; the rule that needs it then fails with
`insufficient_data` (FR-GDP-04). Declared excursions are a list, possibly empty,
never unknown, as for transport subjects.

D2 (applicability): a supplier is read for `alternate_supplier` and `expedite`
options and is absent for `stock_transfer`; the transferring site is read for
`stock_transfer` only. All nine rules still apply (P-30).

D4: the list of declared options is itself an input (`PlannerRequest.supply_option_list`),
so an explicit empty list is a fact a result can cite.

`Excursion` lives here so that both the Planner and Compliance contracts can use it.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, Strict, model_validator

from app.models.common import Basis, ContractModel, Day, Hours, InventoryUnits, Key, Money, OptionType, TemperatureC
from app.models.ttce_request import _Record


class Excursion(ContractModel):
    leg_index: Annotated[int, Strict(), Field(ge=1)] | None  # None: shipment-level
    min_c: TemperatureC | None
    max_c: TemperatureC | None
    duration_hours: Hours | None


class SupplierRef(ContractModel):
    supplier_id: Key
    qualified: bool | None  # the record flag, as C-03 does for carriers


class SupplyCarrier(ContractModel):
    carrier_id: Key
    qualified: bool | None


class SupplySite(ContractModel):
    site_id: Key
    gdp_authorized: bool | None


class SupplyTcu(ContractModel):
    tcu_id: Key
    product_min_c: TemperatureC | None
    product_max_c: TemperatureC | None
    ambient_min_c: TemperatureC | None
    ambient_max_c: TemperatureC | None
    validated_duration_hours: Hours | None
    monitoring: bool | None


class SupplyOptionCompliance(ContractModel):
    """The data the nine GDP rules read for one supply option (D1)."""

    supplier: SupplierRef | None  # alternate_supplier and expedite (D2)
    carrier: SupplyCarrier | None
    source_site: SupplySite | None  # stock_transfer only (D2)
    receiving_site: SupplySite | None
    tcu: SupplyTcu | None
    expected_ambient_min_c: TemperatureC | None
    expected_ambient_max_c: TemperatureC | None
    declared_tcu_usage_hours: Hours | None
    excursions: list[Excursion]  # declared product-temperature excursions; may be empty
    released: bool | None
    batch_traceable: bool | None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if any(e.leg_index not in (None, 1) for e in self.excursions):
            raise ValueError("a supply option is one movement: an excursion is shipment-level or on leg 1")
        return self


class SupplyOption(_Record):
    """One supply option (FR-REC-01): a `fact` (user-entered) or a `profile_parameter` (adapter) record (D1)."""

    option_id: Key
    option_type: OptionType
    quantity: InventoryUnits
    arrival_day: Day  # start of day, like every receipt (clock-v1)
    cost: Money | Literal["unknown"]  # FR-REC-01: may be unknown
    compliance: SupplyOptionCompliance

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.ref.kind not in ("fact", "profile_parameter"):
            raise ValueError("a supply option is a fact (user-entered) or a profile_parameter (adapter) record (D1)")
        if self.basis in (Basis.ASSUMPTION, Basis.DERIVED, Basis.UNKNOWN):
            raise ValueError("a supply option record is entered, evidenced, or simulated data, not an assumption or derivation")
        transfer = self.option_type == OptionType.STOCK_TRANSFER
        if transfer and self.compliance.supplier is not None:
            raise ValueError("a stock transfer has no supplier; its transferring site is checked instead (D2)")
        if not transfer and self.compliance.source_site is not None:
            raise ValueError("only a stock transfer has a transferring site (D2)")
        return self
