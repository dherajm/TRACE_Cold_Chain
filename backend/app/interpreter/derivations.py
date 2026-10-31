"""Schema-defined derivations (FR-SEN-11; contracts §2.5).

A derivation is written `"<input> + <input>"` in the analyzer's schema, e.g.
`new_arrival_day = original_arrival_day + delay_days`. It applies only when
every operand has a usable integer fact with an accepted basis. The result is
a fact with basis `derived` that lists its parents in `derived_from`.

- No direct value: the derived fact is created.
- A direct value equal to the derived one: nothing is added.
- A direct value that differs: the derived fact is created next to it, and the
  conflict check raises a question; neither is used (EC-SEN-07).
- After a user resolves that conflict, the derivation is not applied again.
"""

from collections.abc import Callable, Sequence
from dataclasses import replace

from app.interpreter.missing import _usable
from app.models.common import Basis, Confirmation, ExtractionMethod
from app.models.routing import AnalyzerSchemaRef, InputSchemaField
from app.models.scenario import _Fact

INTERPRETER = "scenario_interpreter"
WITHDRAWN = "withdrawn"  # superseded_by of a derived fact whose operands no longer apply


def _operands(derivation: str) -> tuple[str, ...]:
    names = tuple(part.strip() for part in derivation.split("+"))
    if len(names) < 2 or not all(name.isidentifier() for name in names):
        raise ValueError(f"unsupported derivation {derivation!r}; only '<input> + <input>' sums are defined")
    return names


def _fields(schemas: Sequence[AnalyzerSchemaRef]) -> dict[str, InputSchemaField]:
    return {field.name: field for schema in schemas for field in schema.input_schema}


def _apply_derivations(
    facts: Sequence[_Fact],
    schemas: Sequence[AnalyzerSchemaRef],
    answered_unknown: Sequence[str],
    resolved: Sequence[str],
    *,
    now: str,
    ids: Callable[[], str],
) -> tuple[_Fact, ...]:
    """Return the facts with derived facts brought up to date (earlier derived facts superseded if they changed)."""
    fields = _fields(schemas)
    result = list(facts)
    for field in fields.values():
        if field.derivation is None:
            continue
        operands = _operands(field.derivation)
        current = [f for f in result if f.name == field.name and f.extraction_method == ExtractionMethod.DERIVED and f.superseded_by is None]
        parents: list[_Fact] = []
        for name in operands:
            usable = [f for f in _usable(result, name, answered_unknown, resolved) if f.extraction_method != ExtractionMethod.DERIVED]
            accepted = [f for f in usable if name in fields and f.basis in fields[name].accepted_bases and _is_int(f.value)]
            # Missing, unaccepted, or in conflict: no derivation. Facts that agree are no conflict.
            if not usable or len(accepted) != len(usable) or len({f.value for f in accepted}) != 1:
                break
            # Prefer a user-entered fact over adapter data as the recorded parent.
            parents.append(min(accepted, key=lambda f: f.extraction_method == ExtractionMethod.ADAPTER))
        direct = [
            f for f in _usable(result, field.name, answered_unknown, resolved) if f.extraction_method != ExtractionMethod.DERIVED
        ]
        value = sum(parent.value for parent in parents) if len(parents) == len(operands) else None
        wanted = (
            value is not None
            and field.name not in resolved
            and not (len(direct) == 1 and direct[0].value == value)
        )
        keep = [f for f in current if wanted and f.value == value and f.derived_from == tuple(p.fact_id for p in parents)]
        if keep:
            continue
        new_fact = None
        if wanted:
            new_fact = _Fact(
                fact_id=ids(), name=field.name, value=value, unit=field.unit, basis=Basis.DERIVED,
                evidence_ids=(), extraction_method=ExtractionMethod.DERIVED, confirmation=Confirmation.CONFIRMED,
                entered_by=INTERPRETER, entered_at=now, mapping_status="mapped",
                derived_from=tuple(p.fact_id for p in parents), derivation=field.derivation,
            )
        stale = {f.fact_id for f in current}
        replacement = new_fact.fact_id if new_fact else WITHDRAWN
        result = [replace(f, superseded_by=replacement) if f.fact_id in stale else f for f in result]
        if new_fact:
            result.append(new_fact)
    return tuple(result)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
