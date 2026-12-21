"""The outer edge of ``/api/v1/public/*``: a small body limit and an explicit CORS allow-list.

Both apply to these paths only, so the rest of the API keeps the browser's same-origin rule. This
is the outermost middleware: a refused or rate-limited request still carries the CORS headers, and
the landing page can read the reason instead of seeing a network error.

CORS is not access control. It only tells browsers which *other* sites' pages may read these
answers; a script can always call the endpoint, which is why the limits, the size cap and the
review by a person do the protecting.
"""

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import problem

PUBLIC_PREFIX = "/api/v1/public/"
MAX_BODY_BYTES = 16 * 1024


class BodyLimit:
    """Refuse a request body over ``max_bytes`` before anything parses it, whether the size is
    declared (``Content-Length``) or only becomes known while reading (chunked)."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if not declared.isdigit() or int(declared) > self.max_bytes:
            await self._refuse(scope, receive, send)
            return
        read, messages = 0, list[Message]()
        while True:
            message = await receive()
            messages.append(message)
            read += len(message.get("body", b""))
            if read > self.max_bytes:
                await self._refuse(scope, receive, send)
                return
            if message["type"] != "http.request" or not message.get("more_body", False):
                break
        replay = iter(messages)

        async def buffered() -> Message:
            message = next(replay, None)
            return message if message is not None else await receive()

        await self.app(scope, buffered, send)

    async def _refuse(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = problem(status=413, code="PAYLOAD_TOO_LARGE", title="Request too large",
                           detail=f"the request body may be at most {self.max_bytes} bytes")
        await response(scope, receive, send)


class PublicBoundary:
    def __init__(self, app: ASGIApp, *, origins: tuple[str, ...]) -> None:
        self.app = app
        self.public: ASGIApp = BodyLimit(app, MAX_BODY_BYTES)
        if origins:
            self.public = CORSMiddleware(
                self.public, allow_origins=origins, allow_methods=["GET", "POST"],
                allow_headers=["Content-Type", "Idempotency-Key"], allow_credentials=False,
                expose_headers=["Retry-After", "Idempotent-Replayed"], max_age=3600)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        public = scope["type"] == "http" and scope["path"].startswith(PUBLIC_PREFIX)
        await (self.public if public else self.app)(scope, receive, send)
