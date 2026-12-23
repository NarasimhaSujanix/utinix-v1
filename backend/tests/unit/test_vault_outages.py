"""#86: only transport failures leave Vault as `ConnectionError`; real errors pass through."""

from __future__ import annotations

import psycopg
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, ReadTimeoutError
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import DatabaseConfigError

from .fixtures.libpq_connect_failures import (
    CONFIG_CONNECT,
    MERGED_CONFIG,
    MERGED_RETRYABLE,
    NOT_ACCEPTING,
    RETRYABLE_CONNECT,
)


@pytest.mark.parametrize(
    "outage",
    [
        OperationalError("SELECT 1", {}, Exception("connection refused")),
        DBAPIError("SELECT 1", {}, Exception("server closed"), connection_invalidated=True),
        EndpointConnectionError(endpoint_url="http://objects:8333"),
        ReadTimeoutError(endpoint_url="http://objects:8333"),
    ],
    ids=["db-operational", "db-invalidated", "s3-unreachable", "s3-read-timeout"],
)
def test_an_outage_becomes_a_connection_error(outage: Exception) -> None:
    with pytest.raises(ConnectionError) as caught, outages_as_connection_error():
        raise outage
    assert caught.value.__cause__ is outage
    assert "refused" not in str(caught.value)  # names the dependency only


@pytest.mark.parametrize(
    "error",
    [
        IntegrityError("INSERT", {}, Exception("duplicate key")),
        DBAPIError("SELECT 1", {}, Exception("permission denied")),
        ClientError({"Error": {"Code": "NoSuchKey", "Message": "missing"}}, "GetObject"),
        ValueError("stored bytes do not match their recorded size"),
    ],
    ids=["db-constraint", "db-permission", "s3-missing-key", "own-error"],
)
def test_other_errors_pass_through_unchanged(error: Exception) -> None:
    with pytest.raises(type(error)) as caught, outages_as_connection_error():
        raise error
    assert caught.value is error


# ------------------------------------------------- #88: SQLSTATE typing and connect failures
# Ported from the hybrid pipeline's `db_failure` and `connect_failure` tests.


def _raised(error: Exception) -> Exception:
    """What leaves `outages_as_connection_error` when `error` is raised inside it."""
    try:
        with outages_as_connection_error():
            raise error
    except Exception as raised:  # noqa: BLE001 - the test inspects whatever comes out
        return raised
    raise AssertionError("nothing was raised")


def _wrapped(statement: str | None, orig: Exception) -> DBAPIError:
    """The SQLAlchemy error the engine raises for `orig` (its class follows the driver's)."""
    error = DBAPIError.instance(statement, None, orig, psycopg.Error)
    assert isinstance(error, DBAPIError)
    return error


def _connect_error(message: str) -> DBAPIError:
    """psycopg prefixes every libpq connect failure with 'connection failed: '; SQLAlchemy
    names no statement for a failed connect."""
    known = ("connection failed:", "connection is bad:", "failed to resolve host")
    text = message if message.lower().startswith(known) else f"connection failed: {message}"
    return _wrapped(None, psycopg.OperationalError(text))


@pytest.mark.parametrize(
    ("sqlstate", "retried"),
    [("08006", True), ("40001", True), ("40P01", True), ("55P03", True), ("57014", True),
     ("57P01", True), ("53300", True), ("53100", True), ("53200", True), ("58030", True),
     ("53400", False), ("54000", False), ("0A000", False),
     ("22P02", False), ("42501", False), ("42P01", False), ("23505", False)],
)  # fmt: skip
def test_database_errors_are_typed_by_sqlstate(sqlstate: str, retried: bool) -> None:
    error = _wrapped("INSERT ...", psycopg.errors.lookup(sqlstate)("message that may quote a row"))
    raised = _raised(error)
    if retried:
        assert isinstance(raised, ConnectionError)
        assert raised.__cause__ is error
        assert "quote" not in str(raised)
    else:
        assert raised is error, "a deterministic refusal is never retried as an outage"


def test_client_side_errors_without_sqlstate() -> None:
    for orig in (psycopg.OperationalError("lost"), psycopg.InterfaceError("closed")):
        assert isinstance(_raised(_wrapped("INSERT ...", orig)), ConnectionError)
    data_error = _wrapped("INSERT ...", psycopg.DataError("NUL byte"))
    assert _raised(data_error) is data_error


@pytest.mark.parametrize("message", RETRYABLE_CONNECT)
def test_connection_failures_that_retry(message: str) -> None:
    error = _connect_error(message)
    raised = _raised(error)
    assert isinstance(raised, ConnectionError)
    assert raised.__cause__ is error


def test_connection_timeout_class_retries() -> None:
    orig = psycopg.errors.ConnectionTimeout("connection timeout expired")
    assert isinstance(_raised(_wrapped(None, orig)), ConnectionError)


@pytest.mark.parametrize(("message", "kind"), list(CONFIG_CONNECT.items()))
def test_connection_failures_that_are_configuration(message: str, kind: str) -> None:
    raised = _raised(_connect_error(message))
    assert isinstance(raised, DatabaseConfigError)
    assert not isinstance(raised, OSError), "never retried as an outage"
    assert raised.kind == kind
    assert str(raised) == f"database connection refused ({kind})"
    for leak in ("ingest", "nosuch", "ghost", "10.0.0.9", "bogus", "lock_timeout"):
        assert leak not in str(raised), "never the server's text: it names users and hosts"


@pytest.mark.parametrize(("message", "kind"), list(MERGED_CONFIG.items()))
def test_a_definite_refusal_beats_a_refused_sibling_address(message: str, kind: str) -> None:
    raised = _raised(_connect_error(message))
    assert isinstance(raised, DatabaseConfigError)
    assert raised.kind == kind


@pytest.mark.parametrize("message", [*MERGED_RETRYABLE, *NOT_ACCEPTING])
def test_transient_server_conditions_retry(message: str) -> None:
    """Includes the hybrid's `test_not_accepting_connections_is_retryable` (57P03)."""
    assert isinstance(_raised(_connect_error(message)), ConnectionError)


@pytest.mark.parametrize(
    "message",
    ["the connection is closed", "connection socket closed", "consuming input failed: EOF"],
)
def test_a_session_lost_at_commit_is_an_outage_not_configuration(message: str) -> None:
    """SQLAlchemy names no statement for a failed COMMIT either: only psycopg's connect prefix
    makes a failure a connect failure, so a lost session is never read as a misconfiguration."""
    error = _wrapped(None, psycopg.OperationalError(message))
    assert isinstance(_raised(error), ConnectionError)


def test_a_constraint_deferred_to_commit_passes_through() -> None:
    error = _wrapped(None, psycopg.errors.lookup("23505")("duplicate key"))
    assert _raised(error) is error
