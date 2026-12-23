"""The allowlist: the only telemetry fields that may leave a process (invariant I-1).

Every log field, span attribute and metric label passes through ``clean``. A key not listed
here is dropped; a value that is not a short identifier-like token (no spaces, no free text) is
replaced. So a mistake elsewhere, such as ``extra={"question": text}`` or
``error.type=str(exc)``, cannot put a user's words, a name or a number into telemetry.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

type Scalar = str | int | float | bool

ALLOWED_KEYS = frozenset(
    {
        # service and request plumbing
        "service.name",
        "service.version",
        "logger",
        "http.route",
        "http.request.method",
        "http.response.status_code",
        "error.type",
        "exception.frames",
        # model calls (OTel GenAI conventions, content capture off)
        "gen_ai.operation.name",
        "gen_ai.request.model",
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "utinix.alias",
        "utinix.outcome",
        "utinix.items",
        "utinix.first_token_ms",
        "utinix.latency_ms",
        "utinix.retry_after_s",
        "utinix.duration_ms",
        # answer quality (set by Weave and Proof, never with text)
        "utinix.answer.outcome",
        "utinix.citation.result",
        "utinix.lane",
        # Lens parsing (a closed parser name and a page count, never document content)
        "utinix.parser",
        "utinix.pages",
        # Lens quality: closed enums and counts (sandbox, finding, injection flag)
        "utinix.sandbox",
        "utinix.quality.finding",
        "utinix.injection.flag",
    }
)

# An identifier, route template, model id or enum value: no spaces, no free text.
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.:/{}\-]{1,80}$")
# Six or more digits in a row look like an Aadhaar, phone or consumer number (I-6); no allowed
# field legitimately holds one as text (numbers are sent as numbers).
_LONG_DIGITS = re.compile(r"\d{6,}")
REDACTED = "redacted"


def safe_value(value: object) -> Scalar:
    if isinstance(value, bool | int | float):
        return value
    if isinstance(value, str) and _SAFE_VALUE.fullmatch(value) and not _LONG_DIGITS.search(value):
        return value
    return REDACTED


def clean(attrs: Mapping[str, object]) -> dict[str, Scalar]:
    """Keep allowlisted keys with safe values; drop everything else."""
    return {k: safe_value(v) for k, v in attrs.items() if k in ALLOWED_KEYS and v is not None}


def label(value: object, allowed: frozenset[str] | None = None) -> str:
    """A metric label value: safe, and from a closed set when one is given (cardinality)."""
    v = safe_value(value)
    text = str(v) if not isinstance(v, str) else v
    if allowed is not None and text not in allowed:
        return "other"
    return text
