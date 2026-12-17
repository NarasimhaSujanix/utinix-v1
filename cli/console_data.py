"""Counts for the console's Data page: the synthetic sources and Utinix's own dev database.

Counts, sizes, table names and timestamps only. No query here selects a row's contents, and
nothing from a database error is returned: a database that is down, paused or not built simply
shows as `up: false` or `null` (I-1). Connections use the DSNs of `utinix_synth.db`, wait at
most two seconds, and each database is asked in its own thread.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Final, LiteralString, cast

import psycopg
from console_base import Cached, iso

from utinix_synth import db

KEYS_FILE = db.RUNTIME / "answer-keys.json"
CONNECT_TIMEOUT_S = 2  # libpq's minimum
STATEMENT_TIMEOUT_MS = 2000
MAX_TABLES = 60
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="data")

_TABLES: Final = """
SELECT s.schemaname || '.' || s.relname,
       GREATEST(s.n_live_tup, c.reltuples::bigint, 0)
FROM pg_stat_user_tables s JOIN pg_class c ON c.oid = s.relid
WHERE s.schemaname <> 'synth'
ORDER BY 2 DESC, 1
"""
_IDENTITY: Final = """
SELECT (SELECT count(*) FROM identity.app_user),
       (SELECT count(*) FROM identity.app_user WHERE status = 'active'),
       (SELECT count(*) FROM identity.user_group),
       (SELECT count(*) FROM identity.group_member)
"""
# "In force today" as retrieval sees it: effective, and today inside the validity range.
_KNOWLEDGE: Final = """
SELECT (SELECT count(*) FROM knowledge.document),
       (SELECT count(*) FROM knowledge.document_version
         WHERE status = 'effective' AND valid @> now()),
       (SELECT count(*) FROM knowledge.chunk WHERE status = 'effective' AND valid @> now())
"""
_REQUESTS: Final = """
SELECT count(*) FILTER (WHERE started_at > now() - interval '1 hour'), count(*)
FROM gateway.gateway_request
WHERE started_at > now() - interval '1 day'
"""


def _has_secret(name: str) -> bool:
    """`db.secret` would create a missing password file; a console that only reads must not."""
    return (db.RUNTIME / name).is_file()


def _connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(
        dsn,
        connect_timeout=CONNECT_TIMEOUT_S,
        autocommit=True,
        options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
    )


def _row(conn: psycopg.Connection, query: LiteralString) -> tuple[Any, ...] | None:
    """One row of counts, or None when the schema is not there yet."""
    try:
        return conn.execute(query).fetchone()
    except psycopg.Error:
        return None


def source(name: str) -> dict[str, Any]:
    """One source database: table row estimates, size, how far it is loaded, masked views."""
    empty: dict[str, Any] = {
        "name": name,
        "up": False,
        "loaded_until": None,
        "size_mb": None,
        "tables": [],
        "views": 0,
    }
    if not _has_secret("sources-admin-password"):
        return empty
    try:
        with _connect(db.sources_admin_dsn(name)) as conn:
            tables = conn.execute(_TABLES).fetchall()
            size = _row(conn, "SELECT pg_database_size(current_database())")
            views = _row(conn, "SELECT count(*) FROM pg_views WHERE schemaname = 'api'")
            loaded = _row(conn, "SELECT value FROM synth.meta WHERE key = 'loaded_until'")
    except psycopg.Error:
        return empty
    return {
        "name": name,
        "up": True,
        "loaded_until": str(loaded[0]) if loaded else None,
        "size_mb": round(int(size[0]) / 1048576, 1) if size else None,
        "tables": [{"name": str(t), "rows": int(n)} for t, n in tables[:MAX_TABLES]],
        "views": int(views[0]) if views else 0,
    }


def utinix_counts() -> dict[str, dict[str, int] | None]:
    """Identity, knowledge and gateway-log counts from the dev database; each None if missing."""
    result: dict[str, dict[str, int] | None] = {
        "identity": None,
        "knowledge": None,
        "requests": None,
    }
    if not _has_secret("db-admin-password"):
        return result
    try:
        with _connect(db.utinix_admin_dsn()) as conn:
            identity = _row(conn, _IDENTITY)
            knowledge = _row(conn, _KNOWLEDGE)
            requests = _row(conn, _REQUESTS)
    except psycopg.Error:
        return result
    if identity:
        keys = ("users", "active", "groups", "memberships")
        result["identity"] = dict(zip(keys, (int(v) for v in identity), strict=True))
    if knowledge:
        keys = ("documents", "versions_in_force", "chunks_in_force")
        result["knowledge"] = dict(zip(keys, (int(v) for v in knowledge), strict=True))
    if requests:
        result["requests"] = {"last_hour": int(requests[0]), "last_day": int(requests[1])}
    return result


_CASE_ID = re.compile(r"EX-(\d+)")


def case_ids(raw: str) -> list[str]:
    """The EX case ids in the answer-keys file, in number order: keys only, never the answers.
    Other keys in the file (`as_of`, sample tables) are not cases and are left out."""
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []
    ids: dict[str, int] = {}
    for cases in cast(dict[str, Any], data).values():
        for key in cast(dict[str, Any], cases) if isinstance(cases, dict) else ():
            match = _CASE_ID.fullmatch(str(key))
            if match:
                ids[str(key)] = int(match.group(1))
    return sorted(ids, key=lambda case: (ids[case], case))


def answer_keys(path: Path = KEYS_FILE) -> dict[str, Any]:
    try:
        modified = iso(path.stat().st_mtime)
        cases = case_ids(path.read_text(encoding="utf-8"))
    except OSError:
        return {"present": False, "cases": [], "modified": None}
    return {"present": True, "cases": cases, "modified": modified}


def _compute() -> dict[str, Any]:
    sources = list(_POOL.map(source, db.SOURCE_DATABASES))
    return {"sources": sources, **utinix_counts(), "answer_keys": answer_keys()}


_DATA = Cached(5, _compute, stale_ok=False)


def overview(live: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """DataOverview of the contract. `live` reports the feed; it is not a database question."""
    data = _DATA.get()
    return {
        "sources": data["sources"],
        "live": live(),
        "identity": data["identity"],
        "knowledge": data["knowledge"],
        "requests": data["requests"],
        "answer_keys": data["answer_keys"],
    }
