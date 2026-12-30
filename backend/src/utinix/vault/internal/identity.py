"""Postgres `SessionStore`: Keystone's sessions through the functions of 0014, 0031 and 0032.

The API login has no grant on `identity.session`; it can only call `identity.sign_in`,
`identity.resolve_session`, `identity.end_session` and the directory sync's three functions,
which set their own organisation context.

Owner: Vault (Indra), for Keystone (Rajesh).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import cast

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.ports import SessionRecord, SignIn


class PostgresSessionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def sign_in(self, sign_in: SignIn) -> uuid.UUID | None:
        async with self._engine.begin() as conn:
            user = await conn.execute(
                sql(
                    "SELECT identity.sign_in(:o, :sub, :name, :email, :groups, :sess, :csrf, "
                    ":exp, :idle)"
                ),
                {
                    "o": sign_in.org_id,
                    "sub": sign_in.subject,
                    "name": sign_in.display_name,
                    "email": sign_in.email,
                    "groups": sorted(sign_in.groups),
                    "sess": sign_in.session_hash,
                    "csrf": sign_in.csrf_hash,
                    "exp": sign_in.expires_at,
                    "idle": sign_in.idle_timeout,
                },
            )
            return cast("uuid.UUID | None", user.scalar_one())

    async def resolve(self, session_hash: bytes) -> SessionRecord | None:
        async with self._engine.begin() as conn:
            row = (
                (
                    await conn.execute(
                        sql("SELECT * FROM identity.resolve_session(:h)"), {"h": session_hash}
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return SessionRecord(
            org_id=cast("uuid.UUID", row["org_id"]),
            user_id=cast("uuid.UUID", row["user_id"]),
            subject=str(row["subject"]),
            display_name=str(row["display_name"]),
            department=cast("str | None", row["department"]),
            groups=frozenset(cast("list[str]", row["groups"])),
            roles=frozenset(cast("list[str]", row["roles"])),
            csrf_hash=bytes(cast("bytes", row["csrf_hash"])),
            expires_at=cast("datetime", row["expires_at"]),
        )

    async def end(self, session_hash: bytes) -> bool:
        async with self._engine.begin() as conn:
            ended = await conn.execute(sql("SELECT identity.end_session(:h)"), {"h": session_hash})
            return bool(ended.scalar_one())

    async def live_subjects(self, org_id: uuid.UUID) -> frozenset[str]:
        async with self._engine.begin() as conn:
            rows = await conn.execute(sql("SELECT identity.live_subjects(:o)"), {"o": org_id})
            return frozenset(str(s) for s in rows.scalars())

    async def sync_groups(self, org_id: uuid.UUID, subject: str, groups: frozenset[str]) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                sql("SELECT identity.sync_groups(:o, :sub, :groups)"),
                {"o": org_id, "sub": subject, "groups": sorted(groups)},
            )

    async def end_user_sessions(self, org_id: uuid.UUID, subject: str) -> int:
        async with self._engine.begin() as conn:
            ended = await conn.execute(
                sql("SELECT identity.end_user_sessions(:o, :sub)"), {"o": org_id, "sub": subject}
            )
            return int(ended.scalar_one())
