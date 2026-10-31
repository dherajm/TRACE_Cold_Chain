"""Simulation Workspace records (AGENT_CONTRACTS.md §8.3; spec §7.5): `EffectiveInputs` (M8 batch 8B).

`EffectiveInputs` is a run's complete input snapshot: one usable fact per input
name, with its value, basis, source, and references, and the inputs the user
answered "unknown" and left missing (FR-SEN-10). In batch 8B it is the
scenario's active, confirmed, mapped facts; variant overrides join it with
`validate_edits` (batch 8D). `Workspace`, `Variant`, and `Run` follow in 8C.
"""

from collections.abc import Sequence
from typing import Self

from pydantic import model_validator

from app.models.common import Confirmation, ContractModel, Key
from app.models.facts import Fact


class EffectiveInputs(ContractModel):
    facts: list[Fact]  # one per input name, in input-name order
    unknown_inputs: list[Key]  # answered "unknown" and left missing; never defaulted

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [fact.name for fact in self.facts]
        if names != sorted(set(names)):
            raise ValueError("one effective fact per input, in input-name order")
        for fact in self.facts:
            if fact.superseded_by is not None or fact.confirmation != Confirmation.CONFIRMED or fact.mapping_status != "mapped":
                raise ValueError(f"fact {fact.fact_id} is not usable: it must be active, confirmed, and mapped")
        if set(self.unknown_inputs) & set(names) or self.unknown_inputs != sorted(set(self.unknown_inputs)):
            raise ValueError("unknown inputs have no fact and are listed once, in order")
        return self

    def get(self, name: str) -> Fact | None:
        return next((fact for fact in self.facts if fact.name == name), None)


def effective_inputs(facts: Sequence[Fact], unknown_inputs: Sequence[str] = ()) -> EffectiveInputs:
    """The usable facts of a scenario as a run's inputs (batch 8B: no overrides yet)."""
    usable = [f for f in facts if f.superseded_by is None and f.confirmation == Confirmation.CONFIRMED
              and f.mapping_status == "mapped"]
    by_name: dict[str, Fact] = {}
    for fact in usable:
        if fact.name in by_name:
            raise ValueError(f"input {fact.name!r} has more than one usable fact: resolve the conflict first (FR-SEN-13)")
        by_name[fact.name] = fact
    return EffectiveInputs(facts=[by_name[name] for name in sorted(by_name)], unknown_inputs=sorted(set(unknown_inputs)))
