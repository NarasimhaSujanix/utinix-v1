"""Connector connections in `integration.*` (migration 0017), tokens sealed per org (0016).

Every call opens its own transaction under the caller's request context, so RLS decides what
is visible and nothing outlives the call: no token is cached (#178, fail closed).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import Row
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.vault.internal.crypto import (
    FieldCipher,
    KeyEncryptionKey,
    SealedValueError,
    field_aad,
    org_cipher,
)
from utinix.vault.ports import (
    CONNECTOR_SLUG,
    Caller,
    ConnectionInfo,
    ConnectionTokens,
    ConnectorKind,
    OAuthTokens,
    Secret,
    TokenUnavailableError,
)

TABLE = "integration.connection"


@asynccontextmanager
async def _as(engine: AsyncEngine, caller: Caller) -> AsyncGenerator[AsyncConnection]:
    async with engine.begin() as conn:
        await conn.execute(
            sql("SELECT ops.set_request_context(:o, :u, '{}', :r)"),
            {"o": caller.org_id, "u": caller.user_id, "r": sorted(caller.roles)},
        )
        yield conn


def _info(r: Row[Any]) -> ConnectionInfo:
    return ConnectionInfo(
        r.id,
        r.connector_id,
        r.owner_user_id,
        r.status,
        r.token_epoch,
        r.access_expires_at,
        tuple(r.scopes),
        r.connected_at,
    )


def _seal(cipher: FieldCipher, where: tuple[UUID, UUID, int], column: str,
          value: Secret | None) -> bytes | None:  # fmt: skip
    if value is None:
        return None
    return cipher.seal(value.reveal().encode(), field_aad(TABLE, column, *where))


def _sealed(
    cipher: FieldCipher, org: UUID, row: UUID, epoch: int, tokens: OAuthTokens
) -> dict[str, object]:
    return {
        "a": _seal(cipher, (org, row, epoch), "access_token", tokens.access_token),
        "r": _seal(cipher, (org, row, epoch), "refresh_token", tokens.refresh_token),
        "x": tokens.expires_at,
        "s": list(tokens.scopes),
    }


def _require_user(caller: Caller) -> UUID:
    if caller.user_id is None:
        raise ValueError("this action needs a signed-in user, not a worker")
    return caller.user_id


class PostgresConnectionStore:
    """`ConnectionStore` on Postgres. Use the `utinix_api` engine for people and the
    `utinix_worker` engine for Relay refresh and sync."""

    def __init__(self, engine: AsyncEngine, kek: KeyEncryptionKey) -> None:
        self._engine = engine
        self._kek = kek

    async def add_connector(
        self, caller: Caller, slug: str, display_name: str, kind: ConnectorKind
    ) -> UUID:
        if not CONNECTOR_SLUG.match(slug):
            raise ValueError("connector slug must be lowercase letters, digits and dashes")
        if "platform_admin" not in caller.roles:
            raise PermissionError("only a platform admin adds connectors")
        async with _as(self._engine, caller) as conn:
            row = await conn.execute(
                sql("INSERT INTO integration.connector (org_id, slug, display_name, kind) "
                    "VALUES (:o, :s, :d, :k) RETURNING id"),
                {"o": caller.org_id, "s": slug, "d": display_name, "k": kind},
            )  # fmt: skip
            return row.scalar_one()

    async def connect(
        self, caller: Caller, connector_id: UUID, tokens: OAuthTokens, *, shared: bool = False
    ) -> ConnectionInfo:
        user = _require_user(caller)
        if shared and "platform_admin" not in caller.roles:
            raise PermissionError("only a platform admin connects for the whole organisation")
        org, owner = caller.org_id, None if shared else user
        async with _as(self._engine, caller) as conn:
            known = await conn.execute(
                sql("SELECT 1 FROM integration.connector WHERE id = :c AND enabled"),
                {"c": connector_id},
            )
            if known.first() is None:
                raise ValueError("no such enabled connector in this organisation")
            cipher = await org_cipher(conn, self._kek, org)
            live = (
                await conn.execute(
                    sql("SELECT id, token_epoch FROM integration.connection "
                        "WHERE connector_id = :c AND owner_user_id IS NOT DISTINCT FROM :u "
                        "AND status <> 'revoked' FOR UPDATE"),
                    {"c": connector_id, "u": owner},
                )
            ).first()  # fmt: skip
            if live is not None:  # reconnect: new tokens under a newer epoch
                epoch = live.token_epoch + 1
                values = _sealed(cipher, org, live.id, epoch, tokens)
                row = await conn.execute(
                    sql("UPDATE integration.connection SET status = 'connected', "
                        "token_epoch = :e, access_token = :a, refresh_token = :r, "
                        "access_expires_at = :x, scopes = :s WHERE id = :i RETURNING id, "
                        "connector_id, owner_user_id, status, token_epoch, access_expires_at, "
                        "scopes, connected_at"),
                    values | {"e": epoch, "i": live.id},
                )  # fmt: skip
                return _info(row.one())
            new_id: UUID = (await conn.execute(sql("SELECT ops.uuid7()"))).scalar_one()
            values = _sealed(cipher, org, new_id, 1, tokens)
            row = await conn.execute(
                sql("INSERT INTO integration.connection (id, org_id, connector_id, "
                    "owner_user_id, connected_by, access_token, refresh_token, "
                    "access_expires_at, scopes) VALUES (:i, :o, :c, :u, :b, :a, :r, :x, :s) "
                    "RETURNING id, connector_id, owner_user_id, status, token_epoch, "
                    "access_expires_at, scopes, connected_at"),
                values | {"i": new_id, "o": org, "c": connector_id, "u": owner, "b": user},
            )  # fmt: skip
            return _info(row.one())

    async def get(self, caller: Caller, connection_id: UUID) -> ConnectionInfo | None:
        async with _as(self._engine, caller) as conn:
            row = await conn.execute(
                sql(
                    "SELECT id, connector_id, owner_user_id, status, token_epoch, "
                    "access_expires_at, scopes, connected_at "
                    "FROM integration.connection WHERE id = :i"
                ),
                {"i": connection_id},
            )
            found = row.first()
            return None if found is None else _info(found)

    async def list_connections(self, caller: Caller) -> list[ConnectionInfo]:
        async with _as(self._engine, caller) as conn:
            rows = await conn.execute(
                sql(
                    "SELECT id, connector_id, owner_user_id, status, token_epoch, "
                    "access_expires_at, scopes, connected_at "
                    "FROM integration.connection ORDER BY connected_at, id"
                )
            )
            return [_info(r) for r in rows]

    async def tokens(self, caller: Caller, connection_id: UUID) -> ConnectionTokens | None:
        async with _as(self._engine, caller) as conn:
            found = (
                await conn.execute(
                    sql("SELECT c.id, c.token_epoch, c.access_token, c.refresh_token, "
                        "c.access_expires_at, c.scopes FROM integration.connection c "
                        "JOIN integration.connector k ON k.id = c.connector_id "
                        "WHERE c.id = :i AND c.status <> 'revoked' AND k.enabled "
                        "AND c.access_token IS NOT NULL"),
                    {"i": connection_id},
                )
            ).first()  # fmt: skip
            if found is None:
                return None
            try:
                cipher = await org_cipher(conn, self._kek, caller.org_id)
            except SealedValueError as exc:  # wrong or rotated-away KEK: fail closed
                raise TokenUnavailableError("stored tokens could not be opened") from exc
        return ConnectionTokens(found.id, found.token_epoch, _open_tokens(cipher, caller, found))

    async def refresh(
        self, caller: Caller, connection_id: UUID, *, epoch: int, tokens: OAuthTokens
    ) -> bool:
        async with _as(self._engine, caller) as conn:
            cipher = await org_cipher(conn, self._kek, caller.org_id)
            values = _sealed(cipher, caller.org_id, connection_id, epoch, tokens)
            row = await conn.execute(
                sql("UPDATE integration.connection SET status = 'connected', access_token = :a, "
                    "refresh_token = COALESCE(:r, refresh_token), access_expires_at = :x, "
                    "scopes = :s WHERE id = :i AND token_epoch = :e AND status <> 'revoked'"),
                values | {"i": connection_id, "e": epoch},
            )  # fmt: skip
            return row.rowcount == 1

    async def revoke(self, caller: Caller, connection_id: UUID) -> bool:
        user = _require_user(caller)
        async with _as(self._engine, caller) as conn:
            row = await conn.execute(
                sql("UPDATE integration.connection SET status = 'revoked', access_token = NULL, "
                    "refresh_token = NULL, token_epoch = token_epoch + 1, revoked_at = now(), "
                    "revoked_by = :u WHERE id = :i AND status <> 'revoked'"),
                {"i": connection_id, "u": user},
            )  # fmt: skip
            return row.rowcount == 1


def _open_tokens(cipher: FieldCipher, caller: Caller, r: Row[Any]) -> OAuthTokens:
    def unseal(column: str, blob: bytes | None) -> Secret | None:
        if blob is None:
            return None
        aad = field_aad(TABLE, column, caller.org_id, r.id, r.token_epoch)
        try:
            return Secret(cipher.open(bytes(blob), aad).decode())
        except SealedValueError as exc:  # never say which value or why (I-1)
            raise TokenUnavailableError("stored tokens could not be opened") from exc

    access = unseal("access_token", r.access_token)
    if access is None:  # the query selects only rows with an access token
        raise TokenUnavailableError("stored tokens could not be opened")
    scopes: Sequence[str] = r.scopes
    return OAuthTokens(access, unseal("refresh_token", r.refresh_token), r.access_expires_at,
                       tuple(scopes))  # fmt: skip
