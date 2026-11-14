"""Structured JSON logging with redaction.

Every log line is one JSON object, so logs can be filtered by field (``run_id``, ``tool``)
instead of grepped as text. Redaction runs *inside* the logging pipeline: a call site that
accidentally logs an email or a token still produces a masked line, because safety that depends
on every caller remembering is not safety.
"""

import logging
import re
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog

REDACTED = "[REDACTED]"
# Keys whose *values* are always masked, whatever they contain.
_SENSITIVE_KEY = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|email|phone)", re.IGNORECASE)
# Values masked wherever they appear, even under an innocent key or inside a message.
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER = re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)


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
        return _BEARER.sub(f"Bearer {REDACTED}", _EMAIL.sub(REDACTED, value))
    return value


def _redact_processor(_logger: Any, _method: str,
                      event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    return {k: redact(v, key=k) for k, v in event_dict.items()}


def configure_logging(*, level: int = logging.INFO) -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,   # run_id / trace_id bound per request
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_processor,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> Any:
    return structlog.get_logger(name)
