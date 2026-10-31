"""Contract boundary of the Scenario Interpreter: `_Fact` -> `Fact` (AGENT_CONTRACTS.md §1.7; spec §7.1).

Direct source: user-entered facts are `user_input`, except values whose basis
is `simulated` (a simulated origin is never relabelled by the intake path);
adapter facts are `simulated`. Derived facts propagate the sources of their
parent facts, and list those parents as supporting inputs under `SEN-DER-01`
(the derivation rule; the formula is recorded in the fact's trace entry).
Facts whose source is not decided are refused rather than labelled:
LLM-proposed and key-value-parsed facts (deferred), and derived facts
withdrawn without a successor (ADR-30 has no field for a withdrawal).
"""

from collections.abc import Mapping

from app.interpreter.derivations import WITHDRAWN
from app.interpreter.rules import SEN_DER_01
from app.models.common import Basis, ExtractionMethod, Source
from app.models.facts import Fact
from app.models.provenance import InputRef, SupportingInput, propagate_source
from app.models.scenario import _Fact

_USER_METHODS = (ExtractionMethod.STRUCTURED_INPUT, ExtractionMethod.CLARIFICATION_ANSWER, ExtractionMethod.WORKSPACE_EDIT)


class FactNotRepresentable(ValueError):
    """The fact's source or supersession cannot be expressed by the current contract."""


def _parents(fact: _Fact, facts: Mapping[str, _Fact]) -> list[_Fact]:
    missing = [parent_id for parent_id in fact.derived_from if parent_id not in facts]
    if missing:
        raise FactNotRepresentable(f"derived fact {fact.fact_id!r} refers to unknown facts {missing}")
    return [facts[parent_id] for parent_id in fact.derived_from]


def _source(fact: _Fact, facts: Mapping[str, _Fact], visiting: frozenset[str] = frozenset()) -> Source:
    if fact.fact_id in visiting:
        raise FactNotRepresentable(f"derivation cycle through fact {fact.fact_id!r}")
    if fact.extraction_method in _USER_METHODS:
        return Source.SIMULATED if fact.basis == Basis.SIMULATED else Source.USER_INPUT
    if fact.extraction_method == ExtractionMethod.ADAPTER:
        return Source.SIMULATED
    if fact.extraction_method == ExtractionMethod.DERIVED:
        parents = _parents(fact, facts)
        return propagate_source([_source(parent, facts, visiting | {fact.fact_id}) for parent in parents])
    raise FactNotRepresentable(f"the source of a {fact.extraction_method} fact is not decided (deferred, P-50)")


def to_fact(fact: _Fact, facts: Mapping[str, _Fact]) -> Fact:
    """Convert one interpreter fact. `facts` maps fact IDs to every fact of the scenario."""
    if fact.superseded_by == WITHDRAWN:
        raise FactNotRepresentable(
            f"fact {fact.fact_id!r} was withdrawn without a successor; superseded_by holds only a fact ID (ADR-30)"
        )
    supporting: list[SupportingInput] = []
    if fact.extraction_method == ExtractionMethod.DERIVED:
        if fact.derivation is None:
            raise FactNotRepresentable(f"derived fact {fact.fact_id!r} has no derivation rule")
        supporting = [
            SupportingInput(ref=InputRef(kind="fact", id=parent.fact_id, path=None), basis=parent.basis,
                            value=parent.value, rule_ids=[SEN_DER_01])
            for parent in _parents(fact, facts)
        ]
    return Fact(
        fact_id=fact.fact_id, name=fact.name, value=fact.value, unit=fact.unit, basis=fact.basis,
        source=_source(fact, facts), evidence_ids=list(fact.evidence_ids), extraction_method=fact.extraction_method,
        confirmation=fact.confirmation, entered_by=fact.entered_by, entered_at=fact.entered_at,
        derived_from=list(fact.derived_from), supporting_inputs=supporting, assumption_kind=fact.assumption_kind,
        rationale=fact.rationale, mapping_status=fact.mapping_status, superseded_by=fact.superseded_by,
    )
