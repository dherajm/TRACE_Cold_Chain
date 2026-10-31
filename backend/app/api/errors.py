"""Error responses (Technical Design §13.1, §13.2; ADR-15, owner-approved 2026-11-01).

Every error is `{"error": {"code", "message", "field"}}` with the status from
the single table `app.models.errors.ERROR_STATUS`. A schema error is 422
`FIELD_INVALID` naming the first offending field. Any unexpected failure is
500 `INTERNAL_ERROR` with a generic message: never a stack trace, secret, or token.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.models.errors import status_of
from app.orchestrator.orchestrator import DomainError

log = logging.getLogger("trace.api")


def error_response(code: str, message: str, field: str | None = None, status: int | None = None) -> JSONResponse:
    return JSONResponse(status_code=status or status_of(code),
                        content={"error": {"code": code, "message": message, "field": field}})


def install(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    def domain(_: Request, exc: DomainError) -> JSONResponse:
        return error_response(exc.error.code, exc.error.message, exc.error.field, exc.status)

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        location = [str(part) for part in first.get("loc", ()) if part not in ("body", "query", "path")]
        return error_response("FIELD_INVALID", str(first.get("msg", "invalid request")), ".".join(location) or None)

    @app.exception_handler(StarletteHTTPException)
    def http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 401: "UNAUTHENTICATED"}.get(exc.status_code, "HTTP_ERROR")
        return error_response(code, "not found" if exc.status_code == 404 else str(exc.detail), status=exc.status_code)

    @app.exception_handler(Exception)
    def unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.error("unexpected failure: %s", type(exc).__name__)  # the type only: never request data or secrets
        return error_response("INTERNAL_ERROR", "an internal error occurred", status=500)
