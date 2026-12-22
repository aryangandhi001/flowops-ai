"""Structured JSON logging with redaction.

Every log line is one JSON object, so logs can be filtered by field (``run_id``, ``tool``)
instead of grepped as text. Redaction runs *inside* the logging pipeline: a call site that
accidentally logs an email or a token still produces a masked line, because safety that depends
on every caller remembering is not safety.
"""

import logging
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any, TextIO

import structlog

from app.core.pii import scrub

REDACTED = "[REDACTED]"
# Keys whose *values* are always masked, whatever they contain.
_SENSITIVE_KEY = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|email|phone)", re.IGNORECASE)
# Values masked wherever they appear, even under an innocent key or inside a message.
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER = re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
# key=value secrets inside a string (a URL's query, a form body): keep the key, mask the value.
_KV_SECRET = re.compile(r"((?:password|passwd|secret|token|api[_-]?key)=)[^&\s\"']+",
                        re.IGNORECASE)


def redact(value: Any, *, key: str = "") -> Any:
    """Return ``value`` with sensitive content masked. Recurses into dicts and lists."""
    if key and _SENSITIVE_KEY.search(key):
        # None hides nothing; masking it would make a stored record claim a value was present.
        return None if value is None else REDACTED
    if isinstance(value, Mapping):
        return {k: redact(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    if isinstance(value, str):
        masked = _KV_SECRET.sub(rf"\g<1>{REDACTED}", _EMAIL.sub(REDACTED, value))
        return _BEARER.sub(f"Bearer {REDACTED}", masked)
    return value


def _redact_processor(_logger: Any, _method: str,
                      event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    # scrub() adds phone numbers, UPI ids and the like to what redact() masks. It is not part of
    # redact() itself because that also prepares the facts a local model reads, and those prompts
    # must not change (test_llm_masking.py).
    return {k: scrub(redact(v, key=k)) for k, v in event_dict.items()}


def _shared_processors() -> list[Any]:
    return [
        structlog.contextvars.merge_contextvars,   # request_id / run_id / tool bound in context
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _redact_processor,
    ]


class _JsonHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """The handler this module installs (so configuring twice never adds a second one). Without
    an explicit stream it writes to whatever ``sys.stdout`` is *now*, not at setup time."""

    def __init__(self, stream: TextIO | None) -> None:
        super().__init__(stream or sys.stdout)
        self._follow_stdout = stream is None

    def emit(self, record: logging.LogRecord) -> None:
        if self._follow_stdout:
            self.stream = sys.stdout
        super().emit(record)


def configure_logging(*, level: int = logging.INFO, stream: TextIO | None = None) -> None:
    """One JSON pipeline for both structlog and the standard library.

    Lines from uvicorn, LangGraph and any ``logging.getLogger`` user go through the same
    processors (context, level, timestamp, redaction) as ``get_logger`` lines, so every line in
    the stream can be filtered by ``request_id`` or ``run_id``. uvicorn's own access log is
    silenced: the API's ``http_request`` event replaces it with structured fields. The root
    logger's existing handlers are kept (pytest's ``caplog`` relies on them). Loggers are not
    cached, so configuring again (the CLI, a test) takes effect for module-level loggers too.
    """
    structlog.configure(
        processors=[*_shared_processors(), structlog.processors.format_exc_info,
                    structlog.processors.JSONRenderer()],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=stream),   # None: sys.stdout at use
        cache_logger_on_first_use=False,
    )
    handler = _JsonHandler(stream)
    handler.setFormatter(structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[structlog.stdlib.add_logger_name, *_shared_processors()],
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.format_exc_info, structlog.processors.JSONRenderer()]))
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if not isinstance(h, _JsonHandler)] + [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers, lg.propagate = [], True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    # HTTP client libraries log every request URL at INFO (LLM adapters use httpx): noise, and a
    # URL can carry a key. Their warnings and errors still come through.
    for name in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str) -> Any:
    return structlog.get_logger(name)
