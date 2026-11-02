"""Domain validation errors returned by pure components (AGENT_CONTRACTS.md §1.5).

Codes are the recommended names in contracts §12. Messages never contain secrets (NFR-05).
"""

from app.models.common import ContractModel


class ContractError(ContractModel):
    code: str
    field: str | None
    message: str


# HTTP status per error code (Technical Design §13.2; contracts §12). Owner decisions 2026-11-01: ADR-15 (one error
# body), P-43 (INVALID_TRANSITION 409, CANDIDATE_NOT_IN_DOSSIER 422, DOSSIER_INVALID 422), C-07
# (CANDIDATE_NOT_COMPLIANT 422), ADR-16 / P-42 (unknown IDs 404), P-15 (unknown question 422), P-37 (simulated
# evidence 422), P-33 (baseline edit 409 VARIANT_LOCKED). Any other domain code is a 422: the request is invalid.
ERROR_STATUS: dict[str, int] = {
    "UNAUTHENTICATED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "INVALID_TRANSITION": 409,
    "STALE_DOSSIER_VERSION": 409,
    "CONCURRENT_MODIFICATION": 409,
    "IDEMPOTENCY_CONFLICT": 409,
    "OPEN_DECISION_EXISTS": 409,
    "VARIANT_LOCKED": 409,
    "DOSSIER_NOT_AVAILABLE": 409,
    "CANDIDATE_NOT_IN_DOSSIER": 422,
    "CANDIDATE_NOT_COMPLIANT": 422,
    "DOSSIER_INVALID": 422,
    "AUDIT_WRITE_FAILED": 500,
    "LLM_UNAVAILABLE": 503,
    "LLM_INVALID_OUTPUT": 502,
    "LLM_PROVIDER_ERROR": 502,
    "RULE_PACK_UNAVAILABLE": 500,
    "INTERNAL_ERROR": 500,
}


def status_of(code: str) -> int:
    return ERROR_STATUS.get(code, 422)
