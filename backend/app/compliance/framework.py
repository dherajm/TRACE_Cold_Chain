"""Compliance Engine: rule-pack validation, selection, and evaluation (FR-CMP-01 to FR-CMP-05, FR-GDP-01 to FR-GDP-07; contracts §7).

Pure: no I/O, clock reads, or randomness. The orchestrator reads the
versioned rule-pack file and passes its parsed JSON in (contracts §7.2); this
module validates it. A missing or invalid pack raises `RulePackUnavailable`,
so no candidate is ever marked compliant (FR-CMP-02, EC-GDP-04).

No parameter, flag, or input disables, skips, or overrides a rule or the
pack selection (FR-CMP-03, FR-GDP-06). Every rule is evaluated for every
candidate, and a candidate is compliant only if all nine pass; all nine
always apply under `gdp_cold_chain` (P-30, owner-approved).

The pack version (`v2`) identifies the rules; `rule_set_version` identifies
the threshold config, and both are recorded (C-09, owner-approved).

Only the numerical kernel is implemented. The contract-facing
`evaluate(ComplianceRequest) -> list[ComplianceResult]` is not: its outputs
need a `source` assignment for TRACE-computed values (C-10). Supply options
are evaluated through an adapter view of a subject (D1, `app.compliance.boundary`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.compliance.gdp_rules import RULES, _RuleResult, _Thresholds
from app.compliance.inputs import _TransportSubject
from app.models.common import RegulatoryProfile

RULE_PACK_UNAVAILABLE = "RULE_PACK_UNAVAILABLE"
COMPLIANCE_CONTRACT_VIOLATED = "COMPLIANCE_CONTRACT_VIOLATED"

GDP_PACK_ID = "gdp_cold_chain_demo"
GDP_PACK_VERSION = "v2"

_PACK_KEYS = {"rule_pack_id", "rule_pack_version", "rule_set_version", "applicability", "rules", "thresholds"}
_THRESHOLD_KEYS = {"product_min_c", "product_max_c", "freezing_max_c"}


class RulePackUnavailable(RuntimeError):
    """A required rule pack is missing or invalid; fail closed (FR-CMP-02, contracts §7.6)."""

    code = RULE_PACK_UNAVAILABLE


class ComplianceContractViolated(ValueError):
    """A caller broke a precondition the orchestrator guarantees."""

    code = COMPLIANCE_CONTRACT_VIOLATED


@dataclass(frozen=True)
class _RulePack:
    rule_pack_id: str
    rule_pack_version: str
    rule_set_version: str
    regulatory_profiles: tuple[str, ...]  # applicability
    rule_ids: tuple[str, ...]
    thresholds: _Thresholds


@dataclass(frozen=True)
class _ComplianceResult:
    candidate_id: str
    rule_results: tuple[_RuleResult, ...]  # all nine, every time (FR-GDP-02)
    compliant: bool  # only if every applicable rule passes (FR-GDP-03)
    compliance_status: Literal["compliant", "non_compliant"]
    rule_pack_id: str
    rule_pack_version: str
    rule_set_version: str


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _invalid(message: str) -> RulePackUnavailable:
    return RulePackUnavailable(f"rule pack invalid: {message}")


def _parse_rule_pack(raw: Any) -> _RulePack:
    """Validate a rule pack's parsed JSON (P-28: JSON, Technical Design default)."""
    if not isinstance(raw, Mapping):
        raise _invalid("not a JSON object")
    if set(raw) != _PACK_KEYS:
        raise _invalid(f"expected exactly the keys {sorted(_PACK_KEYS)}")
    for key in ("rule_pack_id", "rule_pack_version", "rule_set_version"):
        if not isinstance(raw[key], str) or not raw[key].strip():
            raise _invalid(f"{key} must be a non-empty string")
    applicability = raw["applicability"]
    if not (
        isinstance(applicability, Mapping)
        and set(applicability) == {"regulatory_profiles"}
        and isinstance(applicability["regulatory_profiles"], list)
        and applicability["regulatory_profiles"]
        and all(profile in RegulatoryProfile.__members__.values() for profile in applicability["regulatory_profiles"])
    ):
        raise _invalid("applicability must list known regulatory profiles")
    rules = raw["rules"]
    if not isinstance(rules, list) or list(rules) != list(RULES):
        raise _invalid(f"rules must be exactly {list(RULES)}, in order")
    thresholds = raw["thresholds"]
    if not isinstance(thresholds, Mapping) or set(thresholds) != _THRESHOLD_KEYS:
        raise _invalid(f"thresholds must have exactly the keys {sorted(_THRESHOLD_KEYS)}")
    if not all(_is_int(thresholds[key]) for key in _THRESHOLD_KEYS):
        raise _invalid("thresholds must be integer °C")
    if thresholds["product_min_c"] > thresholds["product_max_c"]:
        raise _invalid("product_min_c is above product_max_c")
    return _RulePack(
        rule_pack_id=raw["rule_pack_id"],
        rule_pack_version=raw["rule_pack_version"],
        rule_set_version=raw["rule_set_version"],
        regulatory_profiles=tuple(applicability["regulatory_profiles"]),
        rule_ids=tuple(rules),
        thresholds=_Thresholds(**{key: thresholds[key] for key in _THRESHOLD_KEYS}),
    )


def _select_rule_pack(regulatory_profile: RegulatoryProfile, packs: Sequence[_RulePack]) -> _RulePack:
    """`gdp_cold_chain` selects `gdp_cold_chain_demo` v2 (FR-TRN-06). There is no override input (FR-CMP-03)."""
    if regulatory_profile != RegulatoryProfile.GDP_COLD_CHAIN:
        # none_declared is Should (FR-CMP-04) and is not implemented.
        raise RulePackUnavailable(f"no rule pack is implemented for regulatory profile {regulatory_profile}")
    matches = [
        pack for pack in packs
        if (pack.rule_pack_id, pack.rule_pack_version) == (GDP_PACK_ID, GDP_PACK_VERSION)
        and regulatory_profile in pack.regulatory_profiles
    ]
    if len(matches) != 1:
        found = "missing" if not matches else "provided more than once"
        raise RulePackUnavailable(f"rule pack {GDP_PACK_ID} {GDP_PACK_VERSION} is {found}")
    return matches[0]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ComplianceContractViolated(message)


def _ordered(low: int | None, high: int | None) -> bool:
    return low is None or high is None or low <= high


def _optional_int(value: object, minimum: int | None = None) -> bool:
    """None, or an integer (never a bool or float; CLAUDE.md §4.2) of at least `minimum`."""
    return value is None or (_is_int(value) and (minimum is None or value >= minimum))  # type: ignore[operator]


def _optional_bool(value: object) -> bool:
    return value is None or isinstance(value, bool)


def _check_subject(subject: _TransportSubject) -> None:
    """Malformed subject data is a contract violation, never a guessed pass or fail.

    Missing values (None) are allowed; the rules turn them into insufficient_data.
    Temperatures, hours, and indexes must be integers, and flags must be booleans.
    """
    where = f"candidate {subject.candidate_id}"
    indexes = [leg.leg_index for leg in subject.legs]
    _require(all(_is_int(index) for index in indexes) and indexes == list(range(1, len(indexes) + 1)),
             f"{where}: legs must be numbered 1, 2, … in order")
    _require(_optional_bool(subject.shipment_released) and _optional_bool(subject.shipment_batch_traceable),
             f"{where}: shipment flags must be booleans")
    _require(all(party is None or _optional_bool(party.qualified) for _, party in subject.parties),
             f"{where}: a party's qualification must be a boolean")
    _require(all(site is None or _optional_bool(site.gdp_authorized) for _, site in subject.sites),
             f"{where}: a site's GDP authorization must be a boolean")
    tcus: dict[str, object] = {}
    for leg in subject.legs:
        at = f"{where} leg {leg.leg_index}"
        _require(_optional_int(leg.handling_hours, 0), f"{at}: handling hours must be a non-negative integer")
        _require(_optional_int(leg.expected_ambient_min_c) and _optional_int(leg.expected_ambient_max_c),
                 f"{at}: expected ambient temperatures must be integer °C")
        _require(_ordered(leg.expected_ambient_min_c, leg.expected_ambient_max_c), f"{at}: expected ambient minimum is above its maximum")
        _require(leg.carrier is None or _optional_bool(leg.carrier.qualified), f"{at}: carrier qualification must be a boolean")
        _require(leg.arrival_node is None or _optional_bool(leg.arrival_node.gdp_authorized), f"{at}: GDP authorization must be a boolean")
        tcu = leg.tcu
        if tcu is not None:
            _require(tcus.setdefault(tcu.tcu_id, tcu) == tcu, f"{where}: TCU {tcu.tcu_id} is defined twice differently")
            _require(
                all(_optional_int(v) for v in (tcu.product_min_c, tcu.product_max_c, tcu.ambient_min_c, tcu.ambient_max_c))
                and _optional_int(tcu.validated_duration_hours, 0)
                and _optional_bool(tcu.monitoring),
                f"{where}: TCU {tcu.tcu_id} needs integer temperatures and duration, and a boolean monitoring flag",
            )
            _require(_ordered(tcu.product_min_c, tcu.product_max_c) and _ordered(tcu.ambient_min_c, tcu.ambient_max_c),
                     f"{where}: TCU {tcu.tcu_id} has a range whose minimum is above its maximum")
    if subject.tcu_usage is not None:
        _require(all(isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[0], str) for entry in subject.tcu_usage),
                 f"{where}: TCU usage entries must be (TCU ID, hours) pairs")
        usage_ids = [tcu_id for tcu_id, _ in subject.tcu_usage]
        _require(len(usage_ids) == len(set(usage_ids)), f"{where}: TCU usage lists a TCU more than once")
        _require(all(_is_int(hours) and hours >= 0 for _, hours in subject.tcu_usage), f"{where}: TCU usage hours must be non-negative integers")
    for excursion in subject.excursions:
        _require(excursion.leg_index is None or (_is_int(excursion.leg_index) and excursion.leg_index in indexes),
                 f"{where}: an excursion is declared on leg {excursion.leg_index}, which this alternative does not have")
        _require(_optional_int(excursion.min_c) and _optional_int(excursion.max_c) and _optional_int(excursion.duration_hours, 0),
                 f"{where}: an excursion needs integer °C and non-negative integer hours")
        _require(_ordered(excursion.min_c, excursion.max_c), f"{where}: an excursion's minimum is above its maximum")


def _evaluate(
    regulatory_profile: RegulatoryProfile, packs: Sequence[_RulePack], subjects: Sequence[_TransportSubject]
) -> tuple[_ComplianceResult, ...]:
    """Every rule for every candidate (FR-GDP-02, FR-CMP-05), ordered by candidate ID (P-21)."""
    pack = _select_rule_pack(regulatory_profile, packs)
    ids = [subject.candidate_id for subject in subjects]
    if len(ids) != len(set(ids)):
        raise ComplianceContractViolated("duplicate candidate IDs")
    for subject in subjects:
        _check_subject(subject)
    results = []
    for subject in sorted(subjects, key=lambda s: s.candidate_id):
        rule_results = tuple(RULES[rule_id](subject, pack.thresholds) for rule_id in pack.rule_ids)
        compliant = all(result.passed for result in rule_results)
        results.append(
            _ComplianceResult(
                candidate_id=subject.candidate_id,
                rule_results=rule_results,
                compliant=compliant,
                compliance_status="compliant" if compliant else "non_compliant",
                rule_pack_id=pack.rule_pack_id,
                rule_pack_version=pack.rule_pack_version,
                rule_set_version=pack.rule_set_version,
            )
        )
    return tuple(results)
