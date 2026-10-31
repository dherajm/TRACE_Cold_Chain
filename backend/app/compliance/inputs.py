"""Private Compliance Engine inputs (spec §7.6, §10.8; contracts §7.3).

Like the earlier kernels, these are plain structures rather than contract
models, so the engine can run before C-10 decides `source` for TRACE-computed
values. They must not be serialized, persisted, or passed across a component
boundary (Technical Design §5.3).

`None` marks a value the rule needs but the inputs lack; the rule then fails
with reason `insufficient_data` (FR-GDP-04).

Transport alternatives are subjects directly. A supply option is evaluated
through an adapter view of the same subject (owner decision D1, 2026-11-01):
its one movement is one leg, and the parties and sites D2 adds are `parties`
(read by GDP-PARTNER-01, like carriers) and `sites` (read by GDP-PARTNER-02,
regardless of handling hours). Transport subjects leave both empty.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class _Tcu:
    tcu_id: str
    product_min_c: int | None  # validated product range
    product_max_c: int | None
    ambient_min_c: int | None  # validated ambient range
    ambient_max_c: int | None
    validated_duration_hours: int | None
    monitoring: bool | None


@dataclass(frozen=True)
class _Carrier:
    carrier_id: str
    qualified: bool | None  # the dataset flag is the qualification source (C-03, owner-approved)


@dataclass(frozen=True)
class _Node:
    node_id: str
    gdp_authorized: bool | None


@dataclass(frozen=True)
class _SubjectLeg:
    leg_index: int  # 1-based (P-19)
    tcu: _Tcu | None  # None: the leg has no temperature-control unit
    carrier: _Carrier | None
    arrival_node: _Node | None
    handling_hours: int | None
    # The season's climate profile for the leg's segment, or a user override.
    expected_ambient_min_c: int | None
    expected_ambient_max_c: int | None


@dataclass(frozen=True)
class _Excursion:
    leg_index: int | None  # None: shipment-level
    min_c: int | None
    max_c: int | None
    duration_hours: int | None


@dataclass(frozen=True)
class _TransportSubject:
    """One transport alternative, built by the orchestrator from run outputs and reference data."""

    candidate_id: str
    legs: tuple[_SubjectLeg, ...]
    tcu_usage: tuple[tuple[str, int], ...] | None  # TT-10; None when transit is unknown
    excursions: tuple[_Excursion, ...]  # shipment-level, and those declared on this alternative's legs
    shipment_released: bool | None
    shipment_batch_traceable: bool | None
    parties: tuple[tuple[str, _Carrier | None], ...] = ()  # (label, party): a supply option's supplier (D2)
    sites: tuple[tuple[str, _Node | None], ...] = ()  # (label, site): a supply option's sites (D2)
