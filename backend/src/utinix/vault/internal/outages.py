"""Dependency outages leave Vault as the built-in `ConnectionError` (#86, #88).

Callers such as the Lens worker retry `ConnectionError`/`TimeoutError`/`OSError` and quarantine
anything else as a bad document. A database restart or an unreachable object store is an
outage, not a bad document, but it surfaces as SQLAlchemy's `OperationalError` or botocore's
`EndpointConnectionError`, neither of which is a `ConnectionError`. Translate only those
transport failures; every other database or S3 error (constraint, permission, missing key)
passes through unchanged, so a bug is never retried as an outage.

Database errors are typed by SQLSTATE (#88): class 08, class 53 (insufficient resources: disk
full, out of memory, too many connections), class 58 (system error: I/O) and the transient
states below are outages, because they are the server's condition, not the document's (#442).
53400 configuration_limit_exceeded is a setting, and every other state (54000 program limit,
22xxx, 23xxx, 42xxx, 0A000) is deterministic: both pass through. A failed connect has no
SQLSTATE, so it is typed by libpq's text: down, unreachable, starting or out of slots is an
outage; a server that answered and refused us (wrong password, unknown database, SSL, a bad
option) is `DatabaseConfigError`, which no retry fixes.

The message names the dependency only; the original stays chained for operators (I-1: the
chained text is a driver message, never request content).
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

import psycopg
from botocore.exceptions import ConnectionError as BotoConnectionError
from botocore.exceptions import HTTPClientError
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError

from utinix.vault.ports import DatabaseConfigError

_TRANSIENT_SQLSTATES = frozenset({
    "40001",  # serialization_failure
    "40P01",  # deadlock_detected
    "55P03",  # lock_not_available: lock_timeout passed
    "57014",  # query_canceled: statement_timeout passed
    "57P01", "57P02", "57P03",  # admin or crash shutdown, cannot connect now
})  # fmt: skip
# Classes whose every state is the server's condition (#442), less the ones that are settings.
_TRANSIENT_CLASSES = ("08", "53", "58")
_NOT_TRANSIENT = frozenset({"53400"})  # configuration_limit_exceeded: a setting, not an outage

# psycopg's prefixes for a failed connect. SQLAlchemy names no statement for a failed COMMIT
# either, so only these make a failure a connect failure.
_CONNECT_PREFIXES = ("connection failed:", "connection is bad:", "failed to resolve host")
# Only these are "down, retry later". A server that answered and refused us for any other
# reason, or a client-side option error, is configuration; so is an unrecognised message: a
# supervisor must not retry a misconfiguration forever. Every marker has a test.
_CONNECT_RETRYABLE = (
    "connection refused", "no such file or directory",  # nothing listening (TCP, socket)
    "timeout expired", "timed out", "no route to host", "network is unreachable",
    "host is unreachable", "failed to resolve host", "could not translate host name",
    "name resolution", "server closed the connection", "could not receive data",
    "could not send data", "connection reset", "starting up", "shutting down",
    "in recovery mode", "not yet accepting connections", "too many clients",
    "too many connections", "connection slots are reserved", "administrator command",
    "out of memory", "could not fork", "canceling authentication due to timeout",
    "not accepting connections",  # 57P03, e.g. a standby with hot_standby off
)  # fmt: skip
_CONNECT_CONFIG = (  # (marker, kind): the kind is reported, never the server's text
    ("authentication failed", "authentication"), ("pg_hba.conf", "authentication"),
    ("role", "authentication"), ("password", "authentication"),
    ("invalid", "invalid_parameter"), ("requires a value", "invalid_parameter"),
    ("unrecognized", "invalid_parameter"), ("database", "unknown_database"), ("ssl", "ssl"),
)  # fmt: skip


@contextmanager
def outages_as_connection_error() -> Generator[None]:
    try:
        yield
    except DBAPIError as error:
        failure = _database_failure(error)
        if failure is None:
            raise
        raise failure from error
    except (BotoConnectionError, HTTPClientError) as error:
        raise ConnectionError("object store unavailable") from error


def _database_failure(error: DBAPIError) -> Exception | None:
    """The typed failure for `error`, or None when it passes through unchanged."""
    orig = error.orig
    code = getattr(orig, "sqlstate", None)
    message = str(orig).lower()
    if isinstance(code, str) and code:
        transient = code not in _NOT_TRANSIENT and (
            code.startswith(_TRANSIENT_CLASSES) or code in _TRANSIENT_SQLSTATES
        )
    elif isinstance(orig, psycopg.errors.ConnectionTimeout):
        transient = True
    elif isinstance(orig, psycopg.OperationalError) and message.startswith(_CONNECT_PREFIXES):
        return _connect_failure(message)
    else:  # client side, no state: a lost or unusable connection
        transient = isinstance(error, (OperationalError, InterfaceError))
    if transient:
        return ConnectionError("database unavailable")
    return ConnectionError("database connection lost") if error.connection_invalidated else None


def _connect_failure(message: str) -> Exception:
    """A host name with several addresses (`localhost`: ::1 and 127.0.0.1) fails once per
    address, and psycopg joins the failures, one "\\n- host: ..." line each. Each attempt is
    typed on its own, and ONE configuration answer decides: a server that answered "wrong
    password" beats a sibling address that refused the connection."""
    kinds = [_connect_kind(attempt) for attempt in message.split("\n- ")]
    kind = next((k for k in kinds if k is not None), None)
    return ConnectionError("database unavailable") if kind is None else DatabaseConfigError(kind)


def _connect_kind(attempt: str) -> str | None:
    """None when this attempt failed transiently, else its configuration kind. Retryable
    markers are read first: "too many connections for role" names a role and "the database
    system is starting up" a database, and both are transient."""
    if any(marker in attempt for marker in _CONNECT_RETRYABLE):
        return None
    return next((k for marker, k in _CONNECT_CONFIG if marker in attempt), "refused")
