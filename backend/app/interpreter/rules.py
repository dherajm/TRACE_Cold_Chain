"""Scenario Interpreter rule ID and version (FR-SEN-11; owner decision 2026-10-31).

`SEN-DER-01` is the one derivation rule the interpreter applies: a fact's value
is the integer sum of the facts named by the analyzer schema's derivation
(`"<input> + <input>"`, e.g. `new_arrival_day = original_arrival_day + delay_days`).
The formula itself is schema content, recorded in the trace entry's intermediate
values. `sen-derivation-v1` is the run's `interpreter_derivation_version`.
"""

from app.models.versions import RuleTable

INTERPRETER_DERIVATION_VERSION = "sen-derivation-v1"

SEN_DER_01 = "SEN-DER-01"  # integer sum of the schema-declared operands

DERIVATION_RULE_TABLE = RuleTable(owner="scenario-interpreter", version=INTERPRETER_DERIVATION_VERSION,
                                  rule_ids=[SEN_DER_01])
