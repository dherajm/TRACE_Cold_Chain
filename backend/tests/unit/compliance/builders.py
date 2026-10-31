"""Compliance subjects for unit tests. Generic IDs only; TF-1 subjects are built in tests/regression."""

import json
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

from app.compliance.framework import _ComplianceResult, _evaluate, _parse_rule_pack, _RulePack
from app.compliance.gdp_rules import _RuleResult, _Thresholds
from app.compliance.inputs import _Carrier, _Excursion, _Node, _SubjectLeg, _Tcu, _TransportSubject
from app.models.common import RegulatoryProfile

RULE_PACK_FILE = Path(__file__).resolve().parents[3] / "app" / "compliance" / "rule_packs" / "gdp_cold_chain_demo_v2.json"
LIMITS = _Thresholds(product_min_c=2, product_max_c=8, freezing_max_c=0)

TCU = _Tcu("TCU-1", 2, 8, -20, 40, 100, True)


def raw_pack() -> dict[str, Any]:
    return json.loads(RULE_PACK_FILE.read_text())


@cache
def pack() -> _RulePack:
    return _parse_rule_pack(raw_pack())


def leg(index: int = 1, **fields: Any) -> _SubjectLeg:
    values: dict[str, Any] = {
        "tcu": TCU, "carrier": _Carrier("CAR-1", True), "arrival_node": _Node(f"N-{index}", True),
        "handling_hours": 10, "expected_ambient_min_c": 10, "expected_ambient_max_c": 25,
    }
    return _SubjectLeg(leg_index=index, **{**values, **fields})


def subject(candidate_id: str = "ALT-1", **fields: Any) -> _TransportSubject:
    """A subject that passes all nine rules unless a field is overridden."""
    values: dict[str, Any] = {
        "legs": (leg(1), leg(2)), "tcu_usage": (("TCU-1", 60),), "excursions": (),
        "shipment_released": True, "shipment_batch_traceable": True,
    }
    return _TransportSubject(candidate_id=candidate_id, **{**values, **fields})


def excursion(min_c: int | None, max_c: int | None, leg_index: int | None = None) -> _Excursion:
    return _Excursion(leg_index, min_c, max_c, 6)


def tcu(**fields: Any) -> _Tcu:
    return replace(TCU, **fields)


def evaluate(*subjects: _TransportSubject) -> tuple[_ComplianceResult, ...]:
    return _evaluate(RegulatoryProfile.GDP_COLD_CHAIN, (pack(),), subjects)


def results_of(result: _ComplianceResult) -> dict[str, _RuleResult]:
    return {r.rule_id: r for r in result.rule_results}
