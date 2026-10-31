"""The nine rules of `gdp_cold_chain_demo` v2 (spec §10.8; CLAUDE.md §6; contracts §7.5).

Transport alternatives are evaluated directly, supply options through an adapter
view (`app.compliance.boundary`, owner decision D1); the only additions for them
are the parties GDP-PARTNER-01 reads and the sites GDP-PARTNER-02 reads (D2).

A hackathon demonstration aligned with the intent of the EU GDP guidelines. It
is not validated regulatory logic; any real use needs review by a qualified
Responsible Person / QA.

Each rule returns `{rule_id, passed, reason}`. A rule whose required input is
missing fails with a reason starting `insufficient_data`, which takes
precedence over any other finding (FR-GDP-04). Otherwise the reason starts
`not_met` or `met` (P-29, Technical Design default). Range limits are
inclusive (EC-GDP-03, EC-GDP-05). Only a literal `True` satisfies a flag, so a
malformed value can never produce a pass.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.compliance.inputs import _TransportSubject

INSUFFICIENT_DATA = "insufficient_data"

GDP_TEMP_01 = "GDP-TEMP-01"
GDP_TEMP_02 = "GDP-TEMP-02"
GDP_TEMP_03 = "GDP-TEMP-03"
GDP_TEMP_04 = "GDP-TEMP-04"
GDP_PARTNER_01 = "GDP-PARTNER-01"
GDP_PARTNER_02 = "GDP-PARTNER-02"
GDP_TRANSIT_01 = "GDP-TRANSIT-01"
GDP_STATUS_01 = "GDP-STATUS-01"
GDP_TRACE_01 = "GDP-TRACE-01"


@dataclass(frozen=True)
class _Thresholds:
    """Rule thresholds from the versioned rule-pack config (FR-GDP-05)."""

    product_min_c: int  # the permitted product range, e.g. 2–8 °C
    product_max_c: int
    freezing_max_c: int  # an excursion with min_c at or below this fails GDP-TEMP-02


@dataclass(frozen=True)
class _RuleResult:
    rule_id: str
    passed: bool
    reason: str


def _verdict(rule_id: str, missing: list[str], failures: list[str], met: str) -> _RuleResult:
    if missing:
        return _RuleResult(rule_id, False, f"{INSUFFICIENT_DATA}: {'; '.join(missing)}")
    if failures:
        return _RuleResult(rule_id, False, f"not_met: {'; '.join(failures)}")
    return _RuleResult(rule_id, True, f"met: {met}")


def _no_legs(rule_id: str, subject: _TransportSubject) -> _RuleResult | None:
    if subject.legs:
        return None
    return _RuleResult(rule_id, False, f"{INSUFFICIENT_DATA}: the alternative has no legs")


def temp_01(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Every leg has a TCU whose validated product range lies within the permitted range."""
    if (empty := _no_legs(GDP_TEMP_01, subject)) is not None:
        return empty
    missing, failures = [], []
    for leg in subject.legs:
        tcu = leg.tcu
        if tcu is None:
            failures.append(f"leg {leg.leg_index} has no TCU")
        elif tcu.product_min_c is None or tcu.product_max_c is None:
            missing.append(f"{tcu.tcu_id} has no validated product range")
        elif not limits.product_min_c <= tcu.product_min_c <= tcu.product_max_c <= limits.product_max_c:
            failures.append(
                f"{tcu.tcu_id} on leg {leg.leg_index} is validated for {tcu.product_min_c} to {tcu.product_max_c} °C, "
                f"outside {limits.product_min_c} to {limits.product_max_c} °C"
            )
    return _verdict(GDP_TEMP_01, missing, failures, f"every leg's TCU is validated within {limits.product_min_c} to {limits.product_max_c} °C")


def temp_02(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """No declared product-temperature excursion has min_c at or below freezing."""
    missing, failures = [], []
    for excursion in subject.excursions:
        scope = "shipment" if excursion.leg_index is None else f"leg {excursion.leg_index}"
        if excursion.min_c is None:
            missing.append(f"{scope} excursion has no minimum temperature")
        elif excursion.min_c <= limits.freezing_max_c:
            failures.append(f"{scope} excursion reaches {excursion.min_c} °C")
    return _verdict(GDP_TEMP_02, missing, failures, f"no declared excursion at or below {limits.freezing_max_c} °C")


def temp_03(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Every TCU has continuous monitoring with records."""
    if (empty := _no_legs(GDP_TEMP_03, subject)) is not None:
        return empty
    tcus = {leg.tcu.tcu_id: leg.tcu for leg in subject.legs if leg.tcu is not None}
    if not tcus:
        return _RuleResult(GDP_TEMP_03, False, f"{INSUFFICIENT_DATA}: no leg has a TCU to check")
    missing = [f"{tcu_id} monitoring unknown" for tcu_id, tcu in tcus.items() if tcu.monitoring is None]
    failures = [
        f"{tcu_id} has no continuous monitoring"
        for tcu_id, tcu in tcus.items()
        if tcu.monitoring is not None and tcu.monitoring is not True
    ]
    return _verdict(GDP_TEMP_03, missing, failures, "every TCU has continuous monitoring")


def temp_04(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Every leg's expected ambient lies within its TCU's validated ambient range, and no excursion leaves the product range."""
    if (empty := _no_legs(GDP_TEMP_04, subject)) is not None:
        return empty
    missing, failures = [], []
    for leg in subject.legs:
        tcu = leg.tcu
        if tcu is None:
            missing.append(f"leg {leg.leg_index} has no TCU, so it has no validated ambient range")
        elif tcu.ambient_min_c is None or tcu.ambient_max_c is None:
            missing.append(f"{tcu.tcu_id} has no validated ambient range")
        elif leg.expected_ambient_min_c is None or leg.expected_ambient_max_c is None:
            missing.append(f"leg {leg.leg_index} has no expected ambient range")
        elif not tcu.ambient_min_c <= leg.expected_ambient_min_c <= leg.expected_ambient_max_c <= tcu.ambient_max_c:
            failures.append(
                f"leg {leg.leg_index} expects {leg.expected_ambient_min_c} to {leg.expected_ambient_max_c} °C ambient, "
                f"outside {tcu.tcu_id}'s {tcu.ambient_min_c} to {tcu.ambient_max_c} °C"
            )
    for excursion in subject.excursions:
        scope = "shipment" if excursion.leg_index is None else f"leg {excursion.leg_index}"
        if excursion.min_c is None or excursion.max_c is None:
            missing.append(f"{scope} excursion has no temperature range")
        elif excursion.min_c < limits.product_min_c or excursion.max_c > limits.product_max_c:
            failures.append(
                f"{scope} excursion {excursion.min_c} to {excursion.max_c} °C is outside "
                f"{limits.product_min_c} to {limits.product_max_c} °C"
            )
    return _verdict(GDP_TEMP_04, missing, failures, "ambient within every TCU's validated range; no excursion outside the product range")


def partner_01(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Every carrier on the route is qualified, and so is a supply option's supplier (D2)."""
    if (empty := _no_legs(GDP_PARTNER_01, subject)) is not None:
        return empty
    missing, failures = [], []
    for leg in subject.legs:
        if leg.carrier is None or leg.carrier.qualified is None:
            missing.append(f"leg {leg.leg_index} carrier qualification unknown")
        elif leg.carrier.qualified is not True:
            failures.append(f"carrier {leg.carrier.carrier_id} on leg {leg.leg_index} is not qualified")
    for label, party in subject.parties:
        if party is None or party.qualified is None:
            missing.append(f"{label} qualification unknown")
        elif party.qualified is not True:
            failures.append(f"{label} {party.carrier_id} is not qualified")
    met = "every carrier and supplier is qualified" if subject.parties else "every carrier is qualified"
    return _verdict(GDP_PARTNER_01, missing, failures, met)


def partner_02(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Every node with handling hours greater than 0 is GDP-authorized."""
    if (empty := _no_legs(GDP_PARTNER_02, subject)) is not None:
        return empty
    missing, failures = [], []
    for leg in subject.legs:
        if leg.handling_hours is None:
            missing.append(f"leg {leg.leg_index} handling hours unknown")
        elif leg.handling_hours > 0:
            node = leg.arrival_node
            if node is None or node.gdp_authorized is None:
                missing.append(f"GDP authorization of the handling node on leg {leg.leg_index} unknown")
            elif node.gdp_authorized is not True:
                failures.append(f"handling node {node.node_id} is not GDP-authorized")
    for label, site in subject.sites:
        if site is None or site.gdp_authorized is None:
            missing.append(f"GDP authorization of the {label} unknown")
        elif site.gdp_authorized is not True:
            failures.append(f"{label} {site.node_id} is not GDP-authorized")
    met = "every site is GDP-authorized" if subject.sites else "every handling node is GDP-authorized"
    return _verdict(GDP_PARTNER_02, missing, failures, met)


def transit_01(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Every TCU's usage hours (TT-10) are at or below its validated duration."""
    if (empty := _no_legs(GDP_TRANSIT_01, subject)) is not None:
        return empty
    if subject.tcu_usage is None:
        return _RuleResult(GDP_TRANSIT_01, False, f"{INSUFFICIENT_DATA}: TCU usage hours are unknown")
    tcus = {leg.tcu.tcu_id: leg.tcu for leg in subject.legs if leg.tcu is not None}
    usage = dict(subject.tcu_usage)
    missing = [f"no usage hours for {tcu_id}" for tcu_id in tcus if tcu_id not in usage]
    missing += [f"usage reported for {tcu_id}, which no leg uses" for tcu_id in usage if tcu_id not in tcus]
    failures = []
    for tcu_id, hours in usage.items():
        tcu = tcus.get(tcu_id)
        if tcu is None:
            continue
        if tcu.validated_duration_hours is None:
            missing.append(f"{tcu_id} has no validated duration")
        elif hours > tcu.validated_duration_hours:
            failures.append(f"{tcu_id} used {hours} h, above its validated {tcu.validated_duration_hours} h")
    if not tcus:
        missing.append("no leg has a TCU")
    return _verdict(GDP_TRANSIT_01, missing, failures, "every TCU is used within its validated duration")


def status_01(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Stock is released (not quarantined, rejected, or recalled)."""
    released = subject.shipment_released
    missing = ["release status unknown"] if released is None else []
    failures = ["the shipment is not released"] if released is not None and released is not True else []
    return _verdict(GDP_STATUS_01, missing, failures, "the shipment is released")


def trace_01(subject: _TransportSubject, limits: _Thresholds) -> _RuleResult:
    """Batch or lot traceability is maintained end to end."""
    traceable = subject.shipment_batch_traceable
    missing = ["batch traceability unknown"] if traceable is None else []
    failures = ["batch traceability is not maintained"] if traceable is not None and traceable is not True else []
    return _verdict(GDP_TRACE_01, missing, failures, "batch traceability is maintained")


# In the order of CLAUDE.md §6.
RULES: dict[str, Callable[[_TransportSubject, _Thresholds], _RuleResult]] = {
    GDP_TEMP_01: temp_01,
    GDP_TEMP_02: temp_02,
    GDP_TEMP_03: temp_03,
    GDP_TEMP_04: temp_04,
    GDP_PARTNER_01: partner_01,
    GDP_PARTNER_02: partner_02,
    GDP_TRANSIT_01: transit_01,
    GDP_STATUS_01: status_01,
    GDP_TRACE_01: trace_01,
}
