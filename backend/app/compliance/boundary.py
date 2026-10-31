"""Contract boundary of the Compliance Engine (AGENT_CONTRACTS.md §7.3, §7.4, §8.3; owner decisions D1, D2).

`run_compliance_request` validates the rule pack with the unchanged kernel
(`_parse_rule_pack`), selects it, and evaluates all nine rules for every
candidate. A TCU usage value that is unknown or a placeholder makes the kernel's
usage unknown, so GDP-TRANSIT-01 fails with insufficient_data (FR-GDP-04).
`compliance_trace_drafts` (in `trace`) describes the outputs; once the caller
has built the run's trace, `compliance_results` assembles the
`ComplianceResult`s, each with the provenance of its rule entries.

A supply option is evaluated through an adapter view (D1): its one movement is
one leg with its TCU, carrier, and expected ambient; its TCU usage is the
declared usage hours; its excursions and flags are its own. Its supplier
(alternate_supplier, expedite) is a party for GDP-PARTNER-01, and its sites
(the transferring site of a stock transfer, then the receiving site) are sites
for GDP-PARTNER-02 (D2). A null value is passed as unknown, so its rule fails
with insufficient_data; an unknown TCU is labelled "the option's TCU".
"""

from collections.abc import Mapping

from app.compliance.framework import _ComplianceResult, _evaluate, _parse_rule_pack
from app.compliance.inputs import _Carrier, _Excursion, _Node, _SubjectLeg, _Tcu, _TransportSubject
from app.models.common import OptionType, Source, json_pointer
from app.models.compliance import ComplianceRequest, ComplianceResult, ComplianceSubject, RuleResult
from app.models.provenance import InputValue, propagate_source
from app.models.supply import SupplyOption
from app.models.traces import TraceEntry
from app.models.ttce_request import _Record


def _known(value: "InputValue[object]") -> object:
    return None if value.value == "unknown" else value.value


def to_kernel_subject(subject: ComplianceSubject) -> _TransportSubject:
    usage = subject.tcu_usage
    known = all(value.value is not None for value in usage.values())
    return _TransportSubject(
        candidate_id=subject.candidate_id,
        legs=tuple(
            _SubjectLeg(
                leg_index=leg.leg_index,
                tcu=None if leg.tcu is None else _Tcu(
                    leg.tcu.tcu_id, leg.tcu.product_min_c, leg.tcu.product_max_c, leg.tcu.ambient_min_c,
                    leg.tcu.ambient_max_c, leg.tcu.validated_duration_hours, leg.tcu.monitoring),
                carrier=None if leg.carrier is None else _Carrier(leg.carrier.carrier_id, leg.carrier.qualified),
                arrival_node=None if leg.arrival_node is None else _Node(leg.arrival_node.node_id, leg.arrival_node.gdp_authorized),
                handling_hours=_known(leg.handling_hours),  # type: ignore[arg-type]
                expected_ambient_min_c=_known(leg.expected_ambient_min_c),  # type: ignore[arg-type]
                expected_ambient_max_c=_known(leg.expected_ambient_max_c),  # type: ignore[arg-type]
            )
            for leg in subject.legs),
        tcu_usage=tuple((tcu_id, value.value) for tcu_id, value in usage.items()) if known else None,  # type: ignore[misc]
        excursions=tuple(_Excursion(e.leg_index, e.min_c, e.max_c, e.duration_hours)
                         for e in subject.excursions.value),  # type: ignore[union-attr]
        shipment_released=_known(subject.shipment_released),  # type: ignore[arg-type]
        shipment_batch_traceable=_known(subject.shipment_batch_traceable),  # type: ignore[arg-type]
    )


UNKNOWN_TCU = "the option's TCU"


def supply_view(option: SupplyOption) -> _TransportSubject:
    """The adapter view of a supply option (D1, D2): one movement as one leg, its supplier and sites added."""
    data = option.compliance
    tcu = data.tcu
    tcu_id = UNKNOWN_TCU if tcu is None else tcu.tcu_id
    kernel_tcu = _Tcu(tcu_id, None, None, None, None, None, None) if tcu is None else _Tcu(
        tcu.tcu_id, tcu.product_min_c, tcu.product_max_c, tcu.ambient_min_c, tcu.ambient_max_c,
        tcu.validated_duration_hours, tcu.monitoring)
    transfer = option.option_type == OptionType.STOCK_TRANSFER

    def site(value: object) -> _Node | None:
        return None if value is None else _Node(value.site_id, value.gdp_authorized)  # type: ignore[attr-defined]

    return _TransportSubject(
        candidate_id=option.option_id,
        legs=(_SubjectLeg(
            leg_index=1, tcu=kernel_tcu,
            carrier=None if data.carrier is None else _Carrier(data.carrier.carrier_id, data.carrier.qualified),
            arrival_node=None, handling_hours=0,  # no handling node: the sites are checked as `sites` (D2)
            expected_ambient_min_c=data.expected_ambient_min_c, expected_ambient_max_c=data.expected_ambient_max_c),),
        tcu_usage=None if data.declared_tcu_usage_hours is None else ((tcu_id, data.declared_tcu_usage_hours),),
        excursions=tuple(_Excursion(e.leg_index, e.min_c, e.max_c, e.duration_hours) for e in data.excursions),
        shipment_released=data.released, shipment_batch_traceable=data.batch_traceable,
        parties=() if transfer else (("supplier", None if data.supplier is None else
                                      _Carrier(data.supplier.supplier_id, data.supplier.qualified)),),
        sites=((("source site", site(data.source_site)),) if transfer else ()) + (("receiving site", site(data.receiving_site)),),
    )


def run_compliance_request(request: ComplianceRequest) -> tuple[_ComplianceResult, ...]:
    """Raises `RulePackUnavailable` for a missing or invalid pack, so no candidate is ever marked compliant."""
    pack = _parse_rule_pack(request.rule_pack_config.model_dump(mode="json"))
    return _evaluate(request.regulatory_profile.value, (pack,),  # type: ignore[arg-type]
                     [to_kernel_subject(subject) for subject in request.candidates]
                     + [supply_view(option) for option in request.supply_options])


def compliance_input_sources(request: ComplianceRequest) -> dict[tuple[str, str], Source]:
    """Each input record's source, for `build_trace` (merged with the TTCE's by the caller)."""
    sources: dict[tuple[str, str], Source] = {}

    def add(record: "_Record | InputValue[object] | SupplyOption | None") -> None:
        if record is None:
            return
        if sources.setdefault((record.ref.kind, record.ref.id), record.source) != record.source:
            raise ValueError(f"{record.ref.kind} {record.ref.id!r} is given two sources")

    add(request.regulatory_profile)
    for option in request.supply_options:
        add(option)
    for subject in request.candidates:
        for record in (subject.route_profile, subject.excursions, subject.shipment_released,
                       subject.shipment_batch_traceable):
            add(record)
        for leg in subject.legs:
            for record in (leg.tcu, leg.carrier, leg.arrival_node, leg.handling_hours, leg.expected_ambient_min_c,
                           leg.expected_ambient_max_c):
                add(record)
    return sources


def compliance_results(
    request: ComplianceRequest, results: tuple[_ComplianceResult, ...], entries: Mapping[str, TraceEntry], *,
    prefix: str,
) -> dict[str, ComplianceResult]:
    """The Compliance Engine's outputs at `prefix`, keyed by candidate ID; the source is propagated over its entries."""
    built: dict[str, ComplianceResult] = {}
    for result in results:
        pointers = [prefix + json_pointer(result.candidate_id, "rule_results", r.rule_id) for r in result.rule_results]
        pointers.append(prefix + json_pointer(result.candidate_id, "compliant"))
        built[result.candidate_id] = ComplianceResult(
            candidate_id=result.candidate_id,
            rule_results={r.rule_id: RuleResult(rule_id=r.rule_id, passed=r.passed, reason=r.reason)
                          for r in result.rule_results},
            compliant=result.compliant, compliance_status=result.compliance_status,
            rule_pack_id=result.rule_pack_id, rule_pack_version=result.rule_pack_version,
            rule_set_version=result.rule_set_version,
            source=propagate_source(entries[pointer].source for pointer in pointers),
        )
    return built
