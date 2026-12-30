"""Start-up for the SIEM shipper: the audit trail to the customer's security monitoring (I-11).

Reads `utinix_audit` in chain order for every org and sends each event as CEF over syslog/TLS
(RFC 5425). When the SIEM is down the cursor stops and the rows wait in Postgres; retention will
not drop a month that still holds unsent rows. Restarting carries on from the cursor.

Environment:
    UTINIX_AUDIT_SHIPPER_DATABASE_URL  a login in ``utinix_audit_shipper`` on ``utinix_audit``
    UTINIX_SIEM_HOST                   the SIEM's syslog/TLS receiver
    UTINIX_SIEM_PORT                   its port (default 6514, the RFC 5425 port)
    UTINIX_SIEM_CA_FILE                CA bundle that signs the SIEM's certificate (required)
    UTINIX_SIEM_SERVER_NAME            name to check on the SIEM's certificate (default: the host)
    UTINIX_SIEM_CERT_FILE, UTINIX_SIEM_KEY_FILE
                                       client certificate and key, when the SIEM asks for one
    UTINIX_SIEM_HOSTNAME               syslog HOSTNAME field (default: this machine's name)

There is no plaintext mode: the audit trail crosses the network only over verified TLS.

Owner: Pulse (Indra).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
from collections.abc import Mapping
from typing import Final

from utinix import __version__
from utinix.audit.siem import (
    ShipConfig,
    SiemUnavailableError,
    SyslogSender,
    TlsSyslogSender,
    ship_once,
    tls_context,
)
from utinix.pulse import METRICS, PulseSettings, configure
from utinix.vault import api as vault
from utinix.vault.ports import AuditFeed

_log = logging.getLogger("utinix.audit.siem_shipper")

IDLE_SECONDS: Final = 2.0
BACKOFF_SECONDS: Final = (5.0, 15.0, 30.0, 60.0)


async def _pause(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def work(
    feed: AuditFeed, sender: SyslogSender, stop: asyncio.Event, *, hostname: str
) -> None:
    config = ShipConfig(version=__version__, hostname=hostname)
    failures = 0
    while not stop.is_set():
        try:
            result = await ship_once(feed, sender, config)
        except SiemUnavailableError as error:
            _log.warning("audit.siem.unavailable", extra={"error.type": error.reason})
        except Exception as error:  # noqa: BLE001 - logged, counted and retried
            # The type only: a database error's message can carry statement parameters (I-1).
            METRICS.siem_failure("store")
            _log.error("audit.siem.error", extra={"error.type": type(error).__name__})
        else:
            failures = 0
            # Behind with nothing sent: the rows are missing, so asking again at once cannot help.
            if result.behind == 0 or result.sent == 0:
                await _pause(stop, IDLE_SECONDS)
            continue
        await _pause(stop, BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS) - 1)])
        failures += 1


def sender_from_env(env: Mapping[str, str]) -> TlsSyslogSender:
    host = env.get("UTINIX_SIEM_HOST", "").strip()
    ca_file = env.get("UTINIX_SIEM_CA_FILE", "").strip()
    if not host or not ca_file:
        raise SystemExit("set UTINIX_SIEM_HOST and UTINIX_SIEM_CA_FILE (TLS is required)")
    context = tls_context(
        ca_file, env.get("UTINIX_SIEM_CERT_FILE") or None, env.get("UTINIX_SIEM_KEY_FILE") or None
    )
    return TlsSyslogSender(
        host,
        int(env.get("UTINIX_SIEM_PORT", "6514")),
        context,
        server_name=env.get("UTINIX_SIEM_SERVER_NAME") or None,
    )


async def run(env: Mapping[str, str]) -> None:
    database_url = env.get("UTINIX_AUDIT_SHIPPER_DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("set UTINIX_AUDIT_SHIPPER_DATABASE_URL")
    sender = sender_from_env(env)
    engine = vault.create_engine(database_url)
    feed = vault.create_audit_feed(engine)
    hostname = env.get("UTINIX_SIEM_HOSTNAME") or socket.gethostname()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # Windows has no loop signal handlers
            loop.add_signal_handler(signum, stop.set)
    _log.info("audit.siem_shipper.started")
    try:
        await work(feed, sender, stop, hostname=hostname)
    finally:
        await sender.close()
        await engine.dispose()
        _log.info("audit.siem_shipper.stopped")


def main() -> None:
    configure(PulseSettings.from_env("utinix-siem-shipper", __version__))
    asyncio.run(run(os.environ))
