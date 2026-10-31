"""Decision state machine (spec §7.8; contracts §11.4; FR-ORC-02).

The allowed transitions are data; any other is refused (`INVALID_TRANSITION`),
changes nothing, and is audited by the caller. P-41 / ADR-22 (owner decision
2026-11-01): a decision that never gets a valid run can be withdrawn from
`DETECTED` through `COMPLIANCE_CHECKED`, in addition to the spec's
pre-routing states.
"""

from app.models.common import DecisionState as S

PIPELINE = (S.DETECTED, S.ASSESSED, S.OPTIONS_GENERATED, S.COMPLIANCE_CHECKED, S.PENDING_APPROVAL)
OPEN_STATES = frozenset(S) - {S.REJECTED, S.EXECUTED_SIMULATED, S.WITHDRAWN}  # FR-SEN-15
WITHDRAWABLE = (S.RECEIVED, S.NEEDS_CLARIFICATION, S.COVERAGE_UNAVAILABLE,
                S.DETECTED, S.ASSESSED, S.OPTIONS_GENERATED, S.COMPLIANCE_CHECKED)  # spec §7.8 + P-41

ALLOWED_TRANSITIONS: frozenset[tuple[S, S]] = frozenset({
    (S.RECEIVED, S.NEEDS_CLARIFICATION), (S.NEEDS_CLARIFICATION, S.RECEIVED),
    (S.RECEIVED, S.COVERAGE_UNAVAILABLE), (S.COVERAGE_UNAVAILABLE, S.RECEIVED),
    (S.RECEIVED, S.DETECTED),
    *zip(PIPELINE, PIPELINE[1:]),
    (S.PENDING_APPROVAL, S.APPROVED), (S.PENDING_APPROVAL, S.REJECTED), (S.APPROVED, S.EXECUTED_SIMULATED),
    *((state, S.WITHDRAWN) for state in WITHDRAWABLE),
})

INVALID_TRANSITION = "INVALID_TRANSITION"


def allowed(current: S, target: S) -> bool:
    return (current, target) in ALLOWED_TRANSITIONS
