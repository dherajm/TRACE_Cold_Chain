"""RunOutputs pointer layout, trace-position catalogue, and presentation order (owner decisions 2026-10-31).

Layout (L-1, N-1, T-4c): collections whose membership depends on the inputs are
objects keyed by the member's own ID (alternatives, candidates, compliance results,
rule results, TCU usage, unavailable modes, and leg adjustments by rule then cause);
sequences fixed by reference data or the horizon are arrays with 0-based indices
(legs, where index = leg_index − 1 per P-19; projection; cost items).

Catalogue (T-4, T-4b, AC-1): every RunOutputs position that holds a calculated
value, or a copy of one, and the classes of value it may hold:

- traced: produced by the trace entry whose output_ref is this position;
- alias: an exact copy of a traced position (T-2), one hop;
- echo: a direct input value with its input reference and no trace entry (T-3);
- intermediate: a copy of a named intermediate value of a trace entry;
- placeholder: a value never computed (unknown or not applicable), referencing its cause.

Positions not listed are metadata (IDs, statuses, reasons, notes, constants, versions).

Presentation order (PO-1) is defined by the functions at the end, never by JSON
object serialization or insertion order.
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.models.common import json_pointer
from app.models.traces import trace_id_for

PositionClass = Literal["traced", "alias", "echo", "intermediate", "placeholder"]
Envelope = Literal["traced_value", "input_value", "plain"]
Bindings = Mapping[str, str]
Resolver = Callable[[Mapping[str, Any], Bindings], "str | None"]
Predicate = Callable[[Mapping[str, Any], Bindings], bool]

# --- Pointer builders ----------------------------------------------------------------------------

_ALTERNATIVES = ("analyzer_output", "transport_estimates", "alternatives")
_CANDIDATES = ("analyzer_output", "recovery", "candidates")

BASELINE_ARRIVAL = json_pointer("analyzer_output", "baseline_arrival")
COST_COMPARABILITY = json_pointer("analyzer_output", "recovery", "cost_comparability")
RECOMMENDED_CANDIDATE = json_pointer("recommended_candidate_id")
DERIVED_INPUTS = json_pointer("derived_inputs")  # SEN-DER-01 outputs, keyed by input name (owner decision 2026-10-31)


def _tokens(rest: Iterable[str | int]) -> tuple[str, ...]:
    return tuple(str(token) for token in rest)


def alternative(profile_id: str, *rest: str | int) -> str:
    return json_pointer(*_ALTERNATIVES, profile_id, *_tokens(rest))


def baseline_impact(*rest: str | int) -> str:
    return json_pointer("analyzer_output", "baseline_impact", *_tokens(rest))


def candidate(candidate_id: str, *rest: str | int) -> str:
    return json_pointer(*_CANDIDATES, candidate_id, *_tokens(rest))


def candidate_impact(candidate_id: str, *rest: str | int) -> str:
    return candidate(candidate_id, "inventory_impact", *rest)


def compliance(candidate_id: str, *rest: str | int) -> str:
    return json_pointer("compliance_results", candidate_id, *_tokens(rest))


def get_at(document: Mapping[str, Any], tokens: Sequence[str]) -> Any:
    """The value at unescaped `tokens`, or None when any step is missing."""
    node: Any = document
    for token in tokens:
        if isinstance(node, Mapping):
            node = node.get(token)
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            node = node[int(token)]
        else:
            return None
        if node is None:
            return None
    return node


# --- Catalogue ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class PositionSpec:
    """A position template: "{name}" matches an object key, "{#name}" an array index."""

    template: tuple[str, ...]
    kinds: frozenset[PositionClass]
    envelope: Envelope
    rule_ids: frozenset[str] = frozenset()  # traced: the entry's rule is one of these
    rule_binding: str | None = None  # traced: the entry's rule equals this binding
    alias: Resolver | None = None  # alias: pointer of the traced position it copies
    intermediate: tuple[tuple[str, ...], str] | None = None  # (entry position template, intermediate key)
    traced_when: Predicate | None = None  # traced only when this holds; metadata otherwise
    null_untraced: bool = False  # a plain null here is "nothing computed" and needs no entry


def _spec(template: tuple[str, ...], kinds: Iterable[PositionClass], envelope: Envelope = "traced_value",
          rules: Iterable[str] = (), **options: Any) -> PositionSpec:
    return PositionSpec(template, frozenset(kinds), envelope, frozenset(rules), **options)


_CHARGE_QUANTITY = {"per_kg": "gross_kg", "per_pallet": "pallets", "per_container": "containers", "per_shipment": "shipments"}


def _charge_quantity_target(document: Mapping[str, Any], b: Bindings) -> str | None:
    basis = get_at(document, (*_ALTERNATIVES, b["profile_id"], "cost", "items", b["#item"], "charge_basis"))
    name = _CHARGE_QUANTITY.get(basis) if isinstance(basis, str) else None
    return None if name is None else alternative(b["profile_id"], "cost", "charge_quantities", name)


def derived_input(name: str) -> str:
    return json_pointer("derived_inputs", name)


def _baseline_arrival_target(document: Mapping[str, Any], b: Bindings) -> str | None:
    """The current plan's TTCE arrival; without a route plan, the derived input whose trace ID the value carries."""
    alternatives = get_at(document, _ALTERNATIVES)
    if isinstance(alternatives, Mapping):
        current = sorted(pid for pid, estimate in alternatives.items()
                         if isinstance(estimate, Mapping) and estimate.get("is_current_plan") is True)
        return alternative(current[0], "arrival_day") if len(current) == 1 else None
    derived, arrival = get_at(document, ("derived_inputs",)), get_at(document, ("analyzer_output", "baseline_arrival"))
    trace_id = arrival.get("trace_id") if isinstance(arrival, Mapping) else None
    if not isinstance(derived, Mapping) or trace_id is None:
        return None
    matches = [derived_input(name) for name in derived if trace_id_for(derived_input(name)) == trace_id]
    return matches[0] if len(matches) == 1 else None


def _cost_line_is_conditional(document: Mapping[str, Any], b: Bindings) -> bool:
    item = get_at(document, (*_ALTERNATIVES, b["profile_id"], "cost", "items", b["#item"]))
    return isinstance(item, Mapping) and (
        str(item.get("condition", "")).startswith("when_disruption_active:") or item.get("category") == "change_fee"
    )


def _impact(field: str) -> Resolver:
    return lambda document, b: candidate_impact(b["candidate_id"], field)


def _clock_specs(prefix: tuple[str, ...]) -> list[PositionSpec]:
    traced: list[tuple[str, str, Envelope]] = [("horizon", "CLK-01", "plain"), ("projection", "CLK-01", "plain"), ("ignored_receipts", "CLK-01", "plain"),
              ("days_of_cover", "CLK-02", "traced_value"), ("breach_day", "CLK-03", "traced_value"),
              ("stockout_day", "CLK-04", "traced_value"), ("last_fully_covered_day", "CLK-05", "traced_value"),
              ("uncovered_days", "CLK-06", "traced_value"), ("total_unmet_demand", "CLK-06", "traced_value"),
              ("min_end_of_day_inventory", "CLK-06", "traced_value"), ("prevents_stockout", "CLK-07", "plain"),
              ("maintains_safety_stock", "CLK-08", "plain")]
    specs = [_spec((*prefix, name), {"traced"}, envelope, {rule}) for name, rule, envelope in traced]
    for group, rule in (("extra_to_avoid_stockout", "CLK-07"), ("extra_to_maintain_safety_stock", "CLK-08")):
        specs += [_spec((*prefix, group, name), {"traced"}, "traced_value", {rule}) for name in ("quantity", "needed_by_day")]
    return specs


_ALT = (*_ALTERNATIVES, "{profile_id}")
_LEG = (*_ALT, "legs", "{#leg}")
_ITEM = (*_ALT, "cost", "items", "{#item}")
_CAND = (*_CANDIDATES, "{candidate_id}")
_RANKING_KEYS = (("k1_prevents_stockout", "REC-RANK-01"), ("k2_maintains_safety_stock", "REC-RANK-02"),
                 ("k3_total_unmet", "REC-RANK-03"), ("k4_arrival_day", "REC-RANK-04"),
                 ("k5_cost", "REC-RANK-05"), ("k6_candidate_id", "REC-RANK-06"))

POSITIONS: tuple[PositionSpec, ...] = (
    # TTCE (T-4c: adjustments keyed by rule, then by cause; Q-1: quote rules)
    _spec((*_LEG, "adjustments", "{rule}", "{cause}", "hours"), {"traced"},
          rules={"TT-01", "TT-02", "TT-03", "TT-05", "TT-06"}, rule_binding="rule"),
    _spec((*_LEG, "travel_hours"), {"traced", "echo"}, rules={"TT-00"}),
    _spec((*_LEG, "end_hour"), {"traced"}, rules={"TT-07"}),
    *(_spec((*_LEG, name), {"intermediate"}, "plain", intermediate=((*_LEG, "end_hour"), name))
      for name in ("start_hour", "duration_hours", "handling_hours")),
    _spec((*_ALT, "total_transit_hours"), {"traced", "placeholder"}, rules={"TT-08", "TQ-01"}),
    _spec((*_ALT, "arrival_day"), {"traced", "placeholder"}, rules={"TT-09"}),
    _spec((*_ALT, "arrival_hour_offset"), {"traced", "placeholder"}, rules={"TT-09"}),
    _spec((*_ALT, "tcu_usage", "{tcu_id}"), {"traced", "placeholder"}, rules={"TT-10"}),
    *(_spec((*_ALT, "cost", "charge_quantities", name), {"traced"}, rules={"TC-01"})
      for name in ("pallets", "gross_kg", "containers", "shipments")),
    _spec((*_ITEM, "charge_quantity"), {"alias"}, alias=_charge_quantity_target, null_untraced=True),
    _spec((*_ITEM, "rate"), {"echo"}, "input_value"),
    _spec((*_ITEM, "applied"), {"traced"}, "plain", {"TC-03", "TC-04"}, traced_when=_cost_line_is_conditional),
    _spec((*_ITEM, "amount"), {"traced", "placeholder"}, rules={"TC-02"}),
    _spec((*_ALT, "cost", "total"), {"traced"}, rules={"TC-05", "TQ-01"}),
    _spec((*_ALT, "cost", "currency"), {"intermediate"}, "plain", intermediate=((*_ALT, "cost", "total"), "currency")),
    _spec((*_ALT, "quote_usage"), {"traced"}, "plain", {"TQ-01", "TQ-02", "TQ-03"}, null_untraced=True),
    # Derived inputs (SEN-DER-01, FR-SEN-11): one entry per active derived fact, keyed by input name
    _spec(("derived_inputs", "{name}"), {"traced"}, rules={"SEN-DER-01"}),
    # Baseline
    # An unknown direct arrival is an echo of its "unknown" input, which lists it as its cause.
    _spec(("analyzer_output", "baseline_arrival"), {"alias", "echo", "placeholder"}, alias=_baseline_arrival_target),
    *_clock_specs(("analyzer_output", "baseline_impact")),
    # Recovery Planner (N-1: `recovery`; R-1: REC-RANK-07 traces every candidate's rank, null included)
    # D4: no candidates, no ranking, so a null cost comparability has no entry.
    _spec(("analyzer_output", "recovery", "cost_comparability"), {"traced"}, "plain", {"REC-RANK-05"},
          null_untraced=True),
    # A transport candidate aliases its TTCE values; a supply option echoes its record (D1).
    _spec((*_CAND, "arrival_day"), {"alias", "echo", "placeholder"},
          alias=lambda document, b: alternative(b["candidate_id"], "arrival_day")),
    _spec((*_CAND, "cost"), {"alias", "echo", "placeholder"},
          alias=lambda document, b: alternative(b["candidate_id"], "cost", "total")),
    _spec((*_CAND, "prevents_stockout"), {"alias"}, "plain", alias=_impact("prevents_stockout"), null_untraced=True),
    _spec((*_CAND, "maintains_safety_stock"), {"alias"}, "plain", alias=_impact("maintains_safety_stock"), null_untraced=True),
    _spec((*_CAND, "resulting_breach_day"), {"alias", "placeholder"}, alias=_impact("breach_day")),
    _spec((*_CAND, "resulting_stockout_day"), {"alias", "placeholder"}, alias=_impact("stockout_day")),
    _spec((*_CAND, "resulting_total_unmet_demand"), {"alias", "placeholder"}, alias=_impact("total_unmet_demand")),
    *_clock_specs((*_CAND, "inventory_impact")),
    *(_spec((*_CAND, "ranking_key_values", key), {"traced"}, "plain", {rule}) for key, rule in _RANKING_KEYS),
    _spec((*_CAND, "rank"), {"traced"}, "plain", {"REC-RANK-07"}),
    # Compliance (G-1)
    _spec(("compliance_results", "{candidate_id}", "rule_results", "{rule_id}"), {"traced"}, "plain", rule_binding="rule_id"),
    _spec(("compliance_results", "{candidate_id}", "compliant"), {"traced"}, "plain", {"CMP-AGG-01"}),
    # Recommendation
    _spec(("recommended_candidate_id",), {"traced"}, "plain", {"REC-SELECT-01"}),
)


def expand(document: Mapping[str, Any], template: Sequence[str]) -> list[tuple[str, Any, dict[str, str]]]:
    """Every concrete (pointer, value, bindings) of a template present in the document, in document order."""
    found: list[tuple[str, Any, dict[str, str]]] = []

    def walk(node: Any, index: int, tokens: tuple[str, ...], bindings: dict[str, str]) -> None:
        if index == len(template):
            found.append((json_pointer(*tokens), node, bindings))
            return
        token = template[index]
        if token.startswith("{#"):
            if isinstance(node, list):
                for position, child in enumerate(node):
                    walk(child, index + 1, (*tokens, str(position)), {**bindings, token[1:-1]: str(position)})
        elif token.startswith("{"):
            if isinstance(node, Mapping):
                for key, child in node.items():
                    walk(child, index + 1, (*tokens, key), {**bindings, token[1:-1]: key})
        elif isinstance(node, Mapping) and token in node:
            child = node[token]
            if child is not None or index == len(template) - 1:
                walk(child, index + 1, (*tokens, token), bindings)

    walk(document, 0, (), {})
    return found


def fill(template: Sequence[str], bindings: Bindings) -> str:
    """The pointer of a template whose placeholders are all bound."""
    return json_pointer(*(bindings[token[1:-1]] if token.startswith("{") else token for token in template))


# --- Presentation order (PO-1) --------------------------------------------------------------------


def by_code_point(keys: Iterable[str]) -> list[str]:
    """Alternatives, candidates (default view), compliance results, unavailable modes (P-21, P-27)."""
    return sorted(keys)


def ranked_order(ranks: Mapping[str, int | None]) -> list[str]:
    """Ranked candidates by rank, then unranked candidates by candidate ID."""
    ranked = sorted((rank, cid) for cid, rank in ranks.items() if rank is not None)
    return [cid for _, cid in ranked] + sorted(cid for cid, rank in ranks.items() if rank is None)


def declared_order(keys: Collection[str], declared: Sequence[str]) -> list[str]:
    """Rule results in the selected rule pack's declared order; the keys must be exactly the declared rules."""
    if set(keys) != set(declared) or len(set(declared)) != len(declared):
        raise ValueError("keys must be exactly the declared, distinct rule IDs")
    return list(declared)


def tcu_order(first_leg_index: Mapping[str, int]) -> list[str]:
    """TCUs by the first leg that uses them, then by TCU ID."""
    return [tcu for _, tcu in sorted((leg, tcu) for tcu, leg in first_leg_index.items())]


def sequence_order(sequences: Mapping[tuple[str, str], int]) -> list[tuple[str, str]]:
    """A leg's (rule, cause) adjustments in application order; sequences must be exactly 0..n−1."""
    if sorted(sequences.values()) != list(range(len(sequences))):
        raise ValueError("adjustment sequences must be exactly 0..n−1")
    return sorted(sequences, key=lambda key: sequences[key])
