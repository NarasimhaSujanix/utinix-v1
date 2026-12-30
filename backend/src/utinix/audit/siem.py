"""Audit rows to the customer's SIEM: CEF over syslog over TLS (I-11, CERT-In).

Each audit event becomes one RFC 5424 syslog message whose body is a CEF:0 line, framed by octet
counting (RFC 5425) on a TLS connection that checks the SIEM's certificate. A client certificate
is sent when one is configured.

Delivery is at least once. The cursor moves only after a batch has been written and flushed, so a
crash or a dropped connection resends from the cursor. Every line carries the org and `seq`
(`externalId`), so the SIEM can drop duplicates, and the chain hashes, so it can check order and
gaps on its own.

Content never leaves: rows hold codes, ids and HMAC pseudonyms only (I-1), exactly as stored.

Owner: Pulse (Indra).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import ssl
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC
from typing import Final, Protocol

from utinix.pulse import METRICS, Metrics
from utinix.vault.ports import AuditFeed, AuditRecord

_log = logging.getLogger("utinix.audit.siem")

VENDOR: Final = "Sujanix"
PRODUCT: Final = "Utinix"
APP_NAME: Final = "utinix"
MSG_ID: Final = "audit"
FACILITY_LOG_AUDIT: Final = 13
BATCH: Final = 500

# outcome -> (CEF severity 0-10, syslog severity)
_SEVERITY: Final = {"success": (3, 6), "denied": (6, 4), "failure": (7, 3)}
_HOSTNAME_BAD = re.compile(r"[^!-~]")  # RFC 5424 PRINTUSASCII, no spaces


class SiemUnavailableError(Exception):
    """The SIEM could not be reached or refused the connection. `reason` is a metric label."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SyslogSender(Protocol):
    async def send(self, frames: Sequence[bytes]) -> None:
        """Write every frame and flush, or raise `SiemUnavailableError`."""
        ...

    async def close(self) -> None: ...


def _header(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _ext(value: str) -> str:
    return value.replace("\\", "\\\\").replace("=", "\\=").replace("\r", "\\r").replace("\n", "\\n")


def cef_line(record: AuditRecord, version: str) -> str:
    """One CEF:0 line for one audit event. Custom fields are labelled, as CEF requires."""
    severity = _SEVERITY[record.outcome][0]
    millis = int(record.at.timestamp() * 1000)
    fields: list[tuple[str, str]] = [
        ("rt", str(millis)),
        ("act", record.action),
        ("cat", record.object_type),
        ("outcome", record.outcome),
        ("externalId", f"{record.org_id}:{record.seq}"),
        ("cs1Label", "orgId"), ("cs1", str(record.org_id)),
        ("cn1Label", "seq"), ("cn1", str(record.seq)),
        ("cs4Label", "hash"), ("cs4", record.hash),
        ("cs5Label", "prevHash"), ("cs5", record.prev_hash),
        ("flexString1Label", "actorKind"), ("flexString1", record.actor_kind),
    ]  # fmt: skip
    if record.actor_hmac is not None:
        fields.append(("suser", record.actor_hmac))
    if record.object_id is not None:
        fields += [("cs2Label", "objectId"), ("cs2", record.object_id)]
    if record.request_id is not None:
        fields += [("cs3Label", "requestId"), ("cs3", str(record.request_id))]
    if record.details:
        details = json.dumps(dict(record.details), sort_keys=True, separators=(",", ":"))
        fields += [("cs6Label", "details"), ("cs6", details)]
    extension = " ".join(f"{k}={_ext(v)}" for k, v in fields)
    head = "|".join(
        _header(v) for v in ("CEF:0", VENDOR, PRODUCT, version, record.action, record.action)
    )
    return f"{head}|{severity}|{extension}"


def syslog_frame(record: AuditRecord, version: str, hostname: str) -> bytes:
    """RFC 5424 message (facility log audit) with RFC 5425 octet-counting framing."""
    pri = FACILITY_LOG_AUDIT * 8 + _SEVERITY[record.outcome][1]
    stamp = record.at.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    host = _HOSTNAME_BAD.sub("_", hostname)[:255] or "-"
    message = f"<{pri}>1 {stamp} {host} {APP_NAME} - {MSG_ID} - {cef_line(record, version)}"
    body = message.encode("utf-8")
    return f"{len(body)} ".encode("ascii") + body


def tls_context(
    ca_file: str, cert_file: str | None = None, key_file: str | None = None
) -> ssl.SSLContext:
    """Checks the SIEM against `ca_file` (TLS 1.2+); sends a client certificate if given."""
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if cert_file:
        context.load_cert_chain(cert_file, key_file or None)
    return context


class TlsSyslogSender:
    """One long-lived TLS connection, opened on first use and reopened after any failure."""

    def __init__(
        self,
        host: str,
        port: int,
        context: ssl.SSLContext,
        *,
        server_name: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._host, self._port, self._context = host, port, context
        self._server_name = server_name or host
        self._timeout = timeout
        self._writer: asyncio.StreamWriter | None = None

    async def _connect(self) -> asyncio.StreamWriter:
        if self._writer is None or self._writer.is_closing():
            _, self._writer = await asyncio.wait_for(
                asyncio.open_connection(
                    self._host, self._port, ssl=self._context, server_hostname=self._server_name
                ),
                timeout=self._timeout,
            )
        return self._writer

    async def send(self, frames: Sequence[bytes]) -> None:
        try:
            writer = await self._connect()
            writer.write(b"".join(frames))
            await asyncio.wait_for(writer.drain(), timeout=self._timeout)
        except ssl.SSLError as error:
            await self.close()
            raise SiemUnavailableError("tls") from error
        except (OSError, TimeoutError) as error:
            await self.close()
            raise SiemUnavailableError("unreachable") from error

    async def close(self) -> None:
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=self._timeout)
            except (OSError, TimeoutError, ssl.SSLError) as error:
                # Closing a connection that already broke: nothing left to flush.
                _log.debug("audit.siem.close_failed", extra={"error.type": type(error).__name__})


@dataclass(frozen=True, slots=True)
class ShipResult:
    sent: int
    behind: int


@dataclass(frozen=True, slots=True)
class ShipConfig:
    version: str  # CEF device version: the Utinix build
    hostname: str  # syslog HOSTNAME
    batch: int = BATCH


async def ship_once(
    feed: AuditFeed,
    sender: SyslogSender,
    config: ShipConfig,
    *,
    metrics: Metrics = METRICS,
) -> ShipResult:
    """Send up to one batch per org, oldest first, and move each org's cursor past it.

    Raises `SiemUnavailableError` after recording the failure on that org's cursor; rows not
    acknowledged stay in the database and go out on the next call.
    """
    positions = await feed.positions()
    sent = 0
    behind = sum(p.behind for p in positions)
    metrics.siem_lag(behind)
    for position in positions:
        if position.behind == 0:
            continue
        rows = await feed.read_after(position.org_id, position.sent, config.batch)
        if not rows:
            continue
        try:
            await sender.send([syslog_frame(r, config.version, config.hostname) for r in rows])
        except SiemUnavailableError as error:
            metrics.siem_failure(error.reason)
            await feed.note_failure(position.org_id, f"siem_{error.reason}")
            raise
        await feed.acknowledge(position.org_id, rows[-1].seq)
        sent += len(rows)
        behind -= len(rows)
        metrics.siem_sent(len(rows), at=time.time())
        metrics.siem_lag(behind)
    return ShipResult(sent=sent, behind=behind)
