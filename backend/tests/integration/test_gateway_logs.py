"""Migration 0010: the request log matches Conduit's record; logs are append-only and private."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import get_args

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from utinix.conduit.ports import GatewayOutcome, GatewayRequestRecord

pytestmark = pytest.mark.integration

ORG = uuid.uuid4()


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as c:
        tx = c.begin()
        c.execute(text("SET LOCAL ROLE utinix_api"))
        yield c
        tx.rollback()


def as_roles(conn: Connection, *roles: str) -> None:
    conn.execute(
        text("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
        {"o": ORG, "u": uuid.uuid4(), "r": list(roles)},
    )


def log_request(conn: Connection, outcome: str = "ok") -> uuid.UUID:
    request = uuid.uuid4()
    conn.execute(
        text("INSERT INTO gateway.gateway_request (request_id, org_id, started_at, route, alias, "
             "model, user_hmac, department, reserved_tokens, prompt_tokens, completion_tokens, "
             "latency_ms, first_token_ms, outcome) VALUES (:r, :o, now(), 'general', 'reason', "
             "'served-model', 'k3J9xQ2mT8vW1zYb', 'Billing', 2048, 900, 300, 1200, 180, :out)"),
        {"r": request, "o": ORG, "out": outcome},
    )  # fmt: skip
    return request


def test_columns_and_outcomes_match_conduits_record(conn: Connection) -> None:
    columns = set(
        conn.execute(
            text("SELECT column_name FROM information_schema.columns "
                 "WHERE table_schema = 'gateway' AND table_name = 'gateway_request'")
        ).scalars()
    )  # fmt: skip
    assert columns - {"org_id"} == set(GatewayRequestRecord.__dataclass_fields__)
    check = conn.execute(
        text("SELECT pg_get_constraintdef(oid) FROM pg_constraint "
             "WHERE conrelid = 'gateway.gateway_request'::regclass AND contype = 'c' "
             "AND pg_get_constraintdef(oid) LIKE '%outcome%'")
    ).scalar_one()  # fmt: skip
    for outcome in get_args(GatewayOutcome):
        assert f"'{outcome}'" in check
    assert check.count("'::text") == len(get_args(GatewayOutcome))


def test_request_log_is_append_only_and_admin_readable(conn: Connection) -> None:
    as_roles(conn, "member")
    log_request(conn)
    count = "SELECT count(*) FROM gateway.gateway_request"
    assert conn.execute(text(count)).scalar_one() == 0
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("UPDATE gateway.gateway_request SET outcome = 'error'"))
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    as_roles(conn, "budget_owner")
    assert conn.execute(text(count)).scalar_one() == 1


def test_unknown_outcome_and_raw_identity_are_rejected(conn: Connection) -> None:
    as_roles(conn, "member")
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(DBAPIError):
        log_request(conn, outcome="exploded")
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    with pytest.raises(DBAPIError):  # an email is not an HMAC
        conn.execute(
            text("INSERT INTO gateway.gateway_request (request_id, org_id, started_at, route, "
                 "alias, user_hmac, reserved_tokens, prompt_tokens, completion_tokens, "
                 "latency_ms, outcome) VALUES (:r, :o, now(), 'general', 'reason', "
                 "'someone@example.com', 0, 0, 0, 0, 'ok')"),
            {"r": uuid.uuid4(), "o": ORG},
        )  # fmt: skip


def test_api_cannot_change_the_model_register(conn: Connection) -> None:
    as_roles(conn, "platform_admin")
    with pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(
            text("INSERT INTO gateway.model_register (org_id, alias, kind, served_model) "
                 "VALUES (:o, 'reason', 'reason', 'm')"),
            {"o": ORG},
        )  # fmt: skip


def test_shield_decisions_are_readable_only_by_security(conn: Connection) -> None:
    as_roles(conn, "member")
    conn.execute(
        text("INSERT INTO governance.shield_decision (org_id, request_id, stage, rule, action, "
             "mode) VALUES (:o, :r, 'ingress', 'pii.aadhaar', 'mask', 'enforce')"),
        {"o": ORG, "r": uuid.uuid4()},
    )  # fmt: skip
    count = "SELECT count(*) FROM governance.shield_decision"
    assert conn.execute(text(count)).scalar_one() == 0
    as_roles(conn, "security_admin")
    assert conn.execute(text(count)).scalar_one() == 1
