"""Structured JSON logs that cannot carry content.

Rules, enforced by ``ContentFilter`` on every handler:
- The message must be a constant event name such as ``cortex.call``; ``%`` arguments are
  discarded. Anything else (an f-string, third-party prose) becomes ``log.redacted``.
- ``extra`` fields pass through the allowlist in ``attributes.py``.
- Exceptions are logged as their type and code locations, never their message.

Logs go to a rotating JSON-lines file that the OTel Collector tails into Loki, and to stderr.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import re
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, TextIO

from utinix.pulse.attributes import clean
from utinix.pulse.tracing import current_ids

_EVENT = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
REDACTED_EVENT = "log.redacted"
# Uvicorn's lifecycle lines are fixed templates, so each gets a constant name instead of
# ``log.redacted`` (#95). Exact templates only (uvicorn 0.57); their ``%`` arguments are still
# dropped, and any other uvicorn message stays redacted.
_UVICORN_EVENTS = {
    "Started server process [%d]": "uvicorn.process.started",
    "Finished server process [%d]": "uvicorn.process.finished",
    "Waiting for application startup.": "uvicorn.startup.waiting",
    "Application startup complete.": "uvicorn.startup.complete",
    "Application startup failed. Exiting.": "uvicorn.startup.failed",
    "Uvicorn running on %s://%s:%d (Press CTRL+C to quit)": "uvicorn.listening",
    "Uvicorn running on %s://[%s]:%d (Press CTRL+C to quit)": "uvicorn.listening",
    "Uvicorn running on socket %s (Press CTRL+C to quit)": "uvicorn.listening",
    "Uvicorn running on unix socket %s (Press CTRL+C to quit)": "uvicorn.listening",
    "Shutting down": "uvicorn.shutdown.started",
    "Waiting for application shutdown.": "uvicorn.shutdown.waiting",
    "Application shutdown complete.": "uvicorn.shutdown.complete",
    "Application shutdown failed. Exiting.": "uvicorn.shutdown.failed",
}


def _event_name(record: logging.LogRecord) -> str:
    msg = record.msg
    if not isinstance(msg, str):
        return REDACTED_EVENT
    if _EVENT.fullmatch(msg):
        return msg
    if record.name == "uvicorn.error":
        return _UVICORN_EVENTS.get(msg, REDACTED_EVENT)
    return REDACTED_EVENT


# Marks a record this filter already cleaned (two handlers share it). An object identity, so a
# caller cannot forge it through ``extra`` and skip the filter.
_CLEANED = object()
_MARK = "_utinix_cleaned"


class ContentFilter(logging.Filter):
    """Rewrites a record in place so only safe fields survive. Never drops a record."""

    _STD: ClassVar[frozenset[str]] = frozenset(
        vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys() | {"message", "asctime"}
    )

    def filter(self, record: logging.LogRecord) -> bool:
        if record.__dict__.get(_MARK) is _CLEANED:  # already cleaned by another handler's filter
            return True
        record.msg = _event_name(record)
        record.args = None
        extras = {k: v for k, v in vars(record).items() if k not in self._STD}
        for key in extras:
            delattr(record, key)
        fields: dict[str, Any] = dict(clean(extras))
        if record.exc_info and record.exc_info[0] is not None:
            exc_type, _, tb = record.exc_info
            fields["error.type"] = exc_type.__name__
            frames = traceback.extract_tb(tb)[-5:]
            fields["exception.frames"] = ";".join(
                f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in frames
            )
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        record.utinix_fields = fields
        ids = current_ids()
        record.utinix_trace = ids
        setattr(record, _MARK, _CLEANED)
        return True


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "event": record.msg if isinstance(record.msg, str) else REDACTED_EVENT,
            "logger": record.name,
            "service": self._service,
        }
        ids: tuple[str, str] | None = getattr(record, "utinix_trace", None)
        if ids:
            out["trace_id"], out["span_id"] = ids
        out.update(getattr(record, "utinix_fields", {}))
        return json.dumps(out, separators=(",", ":"), default=str)


def configure_logging(
    service: str,
    *,
    level: int = logging.INFO,
    log_file: Path | None = None,
    stream: TextIO | None = None,
) -> list[logging.Handler]:
    """Configure the root logger once. The only ``logging`` setup in the codebase."""
    handlers: list[logging.Handler] = [logging.StreamHandler(stream or sys.stderr)]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_file, maxBytes=50 * 1024 * 1024, backupCount=5, encoding="utf-8"
            )
        )
    content_filter = ContentFilter()
    formatter = JsonFormatter(service)
    for h in handlers:
        h.addFilter(content_filter)
        h.setFormatter(formatter)
    root = logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
    for h in handlers:
        root.addHandler(h)
    root.setLevel(level)
    # Uvicorn's access log prints full paths with query strings; Pulse records requests itself.
    logging.getLogger("uvicorn.access").disabled = True
    # httpx logs every request line (URLs); keep only its warnings.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return handlers
