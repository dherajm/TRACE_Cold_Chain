"""Domain validation errors returned by pure components (AGENT_CONTRACTS.md §1.5).

Codes are the recommended names in contracts §12. Messages never contain secrets (NFR-05).
"""

from app.models.common import ContractModel


class ContractError(ContractModel):
    code: str
    field: str | None
    message: str
