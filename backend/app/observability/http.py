"""Per-request log context and a structured access log.

Every request gets a ``request_id`` (the caller's ``X-Request-ID`` if it is well-formed, else a
new one), bound into the log context and echoed back in the response, so one request's lines can
be pulled out of a mixed stream. The ``http_request`` event replaces uvicorn's text access log:
method, path (never the query string, which may carry personal data), status and duration.
Context is cleared at the start of each request, so nothing leaks from the previous one.
"""

import re
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Request, Response

from app.observability.logging import get_logger

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
access_log = get_logger("http")


def install_request_context(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(request: Request,
                              call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        structlog.contextvars.clear_contextvars()
        offered = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = offered if _VALID_REQUEST_ID.match(offered) else uuid.uuid4().hex
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            access_log.info("http_request", method=request.method, path=request.url.path,
                            status=status,
                            duration_ms=round((time.perf_counter() - started) * 1000, 1))
            structlog.contextvars.clear_contextvars()
