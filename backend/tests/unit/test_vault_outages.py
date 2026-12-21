"""#86: only transport failures leave Vault as `ConnectionError`; real errors pass through."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, ReadTimeoutError
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from utinix.vault.internal.outages import outages_as_connection_error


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
