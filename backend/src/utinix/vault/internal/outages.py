"""Dependency outages leave Vault as the built-in `ConnectionError` (#86).

Callers such as the Lens worker retry `ConnectionError`/`TimeoutError`/`OSError` and quarantine
anything else as a bad document. A database restart or an unreachable object store is an
outage, not a bad document, but it surfaces as SQLAlchemy's `OperationalError` or botocore's
`EndpointConnectionError`, neither of which is a `ConnectionError`. Translate only those
transport failures; every other database or S3 error (constraint, permission, missing key)
passes through unchanged, so a bug is never retried as an outage.

The message names the dependency only; the original stays chained for operators (I-1: the
chained text is a driver message, never request content).
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from botocore.exceptions import ConnectionError as BotoConnectionError
from botocore.exceptions import HTTPClientError
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError


@contextmanager
def outages_as_connection_error() -> Generator[None]:
    try:
        yield
    except (OperationalError, InterfaceError) as error:
        raise ConnectionError("database unavailable") from error
    except DBAPIError as error:
        if error.connection_invalidated:
            raise ConnectionError("database connection lost") from error
        raise
    except (BotoConnectionError, HTTPClientError) as error:
        raise ConnectionError("object store unavailable") from error
