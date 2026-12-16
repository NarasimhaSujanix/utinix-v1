"""Request-log plumbing: the HMAC user id, the log event and the write to the sink (AD-GW-10).

Nothing here sees message content. Log fields pass Pulse's allowlist, and the user id and
department never reach a log line at all (I-1).

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging

from utinix.conduit.ports import GatewayRequestRecord, GatewayRequestSink

REQUEST_EVENT = "conduit.request"
REQUEST_LOG_FAILED_EVENT = "conduit.request_log_failed"


def user_hmac(key: bytes, user_id: str) -> str:
    """A stable pseudonym for the request log: HMAC-SHA256 of the user id, as hex."""
    return hmac.new(key, user_id.encode("utf-8"), hashlib.sha256).hexdigest()


def log_request(
    logger: logging.Logger, record: GatewayRequestRecord, *, retry_after_s: int | None = None
) -> None:
    """Emit one ``conduit.request`` event with numbers and enums only."""
    fields: dict[str, object] = {
        "utinix.alias": record.alias,
        "utinix.outcome": record.outcome,
        "utinix.latency_ms": record.latency_ms,
        "utinix.first_token_ms": record.first_token_ms,
        "gen_ai.usage.input_tokens": record.prompt_tokens,
        "gen_ai.usage.output_tokens": record.completion_tokens,
        "gen_ai.request.model": record.model,
        "utinix.retry_after_s": retry_after_s,
    }
    logger.info(REQUEST_EVENT, extra={k: v for k, v in fields.items() if v is not None})


async def write_record(
    sink: GatewayRequestSink,
    record: GatewayRequestRecord,
    logger: logging.Logger,
    *,
    timeout_s: float = 5.0,
) -> bool:
    """Write the row within ``timeout_s``; on failure log the error type and return False.

    A lost row must not fail an answer the user already has, so ``Exception`` (a timeout
    included) is reported, not raised. Cancellation still propagates.
    """
    try:
        async with asyncio.timeout(timeout_s):
            await sink.write(record)
    except Exception as exc:
        logger.exception(
            REQUEST_LOG_FAILED_EVENT,
            extra={"utinix.alias": record.alias, "error.type": type(exc).__name__},
        )
        return False
    return True
