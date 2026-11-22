"""Map errors to RFC 9457 ``application/problem+json`` responses.

One consistent error shape for every failure, with a stable machine-readable ``code``. Unexpected
exceptions are logged with their traceback but returned without internals: stack traces and SQL in
responses help attackers more than users.
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import FlowOpsError
from app.observability.logging import get_logger

PROBLEM_JSON = "application/problem+json"
log = get_logger(__name__)


def problem(*, status: int, code: str, title: str, detail: str,
            extra: dict[str, Any] | None = None, retry_after: int | None = None) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"https://flowops.example/problems/{code.lower().replace('_', '-')}",
        "title": title, "status": status, "detail": detail, "code": code,
    }
    if extra:
        body.update(extra)
    headers: dict[str, str] = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
        body.setdefault("retry_after", retry_after)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers or None)


def unavailable(retry_after: int, detail: str = "the database is unavailable; retry later",
                code: str = "DEPENDENCY_UNAVAILABLE") -> JSONResponse:
    """The one 503 shape: problem+json with Retry-After, which the dashboard honours."""
    return problem(status=503, code=code, title="Temporarily unavailable", detail=detail,
                   retry_after=retry_after)


def _retry_after(request: Request) -> int:
    settings = getattr(request.app.state, "settings", None)
    return int(getattr(settings, "retry_after_seconds", 5))


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(FlowOpsError)
    async def _domain_error(request: Request, exc: FlowOpsError) -> JSONResponse:
        return problem(status=exc.http_status, code=exc.code, title=exc.title,
                       detail=exc.detail, extra=exc.extra,
                       retry_after=_retry_after(request) if exc.http_status == 503 else None)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Only location and message are returned; the rejected input is not echoed back.
        errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        return problem(status=400, code="VALIDATION_ERROR", title="Validation failed",
                       detail="request body or parameters are invalid", extra={"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return problem(status=exc.status_code, code=code, title=str(exc.detail),
                       detail=str(exc.detail))

    @app.exception_handler(OperationalError)
    async def _database_unavailable(request: Request, exc: OperationalError) -> JSONResponse:
        # 04 §errors: the database being unreachable (or a query cancelled by statement_timeout)
        # is a 503, not a 500. No SQL in the response.
        log.error("database_unavailable", path=request.url.path, exc_info=exc)
        return unavailable(_retry_after(request))

    @app.exception_handler(PoolTimeoutError)
    async def _pool_exhausted(request: Request, exc: PoolTimeoutError) -> JSONResponse:
        # Every pooled connection stayed busy for db_pool_timeout_seconds: overload, not a bug.
        log.warning("db_pool_exhausted", path=request.url.path)
        return unavailable(_retry_after(request), detail="the server is busy; retry shortly")

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_exception", path=request.url.path, exc_info=exc)
        return problem(status=500, code="INTERNAL_ERROR", title="Internal error",
                       detail="an unexpected error occurred")
