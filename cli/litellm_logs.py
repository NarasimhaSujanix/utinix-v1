"""Ship the LiteLLM proxy's log to Pulse (Loki, then Grafana) without content (I-1).

The proxy runs in Docker on an internal network (ADR 0027); its log is the container's stdout.
This follows ``docker logs -f utinix-litellm`` and writes one JSON line per event to
``$UTINIX_LOG_DIR/utinix-litellm.jsonl``, the format Pulse's collector already reads for the API
(``deploy/pulse/otelcol.yaml``: ts, level, event, service). Only these fields are kept:

- a request line: method, route and status; health checks are skipped (the console and Docker
  ask every few seconds);
- an error line: its error class (``litellm.APIConnectionError``) and nothing else. LiteLLM's
  error text can quote a request, so it is never copied.

    python3 cli/litellm_logs.py        # runs until stopped; `utinix litellm up` starts it
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

CONTAINER = "utinix-litellm"
SERVICE = "utinix-litellm"
LOG_DIR = Path(os.environ.get("UTINIX_LOG_DIR") or Path.home() / ".local/state/utinix/logs")
ACCESS = re.compile(r'"(?P<method>[A-Z]+) (?P<path>/[^ ?"]*)[^"]*" (?P<status>\d{3})')
ERROR_CLASS = re.compile(r"\blitellm\.(?P<name>[A-Za-z]+(?:Error|Exception))\b")
ERROR_WORDS = re.compile(r"\b(ERROR|CRITICAL|Traceback|Exception)\b")


def event(line: str) -> dict[str, object] | None:
    """The Pulse record for one log line, or None to skip it. Never holds the line's text."""
    access = ACCESS.search(line)
    if access:
        if access["path"].startswith("/health"):
            return None
        status = int(access["status"])
        return {
            "level": "warning" if status >= 400 else "info",
            "event": "litellm.request",
            "http.request.method": access["method"],
            "http.route": access["path"],
            "http.response.status_code": status,
        }
    found = ERROR_CLASS.search(line)
    if found or ERROR_WORDS.search(line):
        return {
            "level": "error",
            "event": "litellm.error",
            "error.type": f"litellm.{found['name']}" if found else "unknown",
        }
    return None


def record(fields: dict[str, object]) -> str:
    now = datetime.now(UTC)
    ts = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}+00:00"
    return json.dumps(
        {"ts": ts, "service": SERVICE, "logger": "litellm.proxy", **fields}, separators=(",", ":")
    )


def follow() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    out = LOG_DIR / f"{SERVICE}.jsonl"
    since = "0s"  # from now on: what happened before this started is not shipped twice
    while True:
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            ["docker", "logs", "-f", "--since", since, CONTAINER],  # noqa: S607
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        lines = proc.stdout or ()  # always set: stdout=PIPE
        with out.open("a", encoding="utf-8") as sink:
            for line in lines:
                fields = event(line)
                if fields is not None:
                    sink.write(record(fields) + "\n")
                    sink.flush()
        proc.wait()
        since = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        time.sleep(5)  # the container stopped or restarted: follow it again when it is back


if __name__ == "__main__":
    try:
        follow()
    except KeyboardInterrupt:
        sys.exit(0)
