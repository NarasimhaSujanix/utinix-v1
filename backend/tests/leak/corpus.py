"""Seeded corpus for the leak gate: two orgs, the utility's groups, every lifecycle state.

Every chunk carries a unique canary token and a one-hot embedding, so a probe can aim lexical or
dense search at one specific forbidden chunk, and any leak is attributable to one row.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Engine, text

ORG_A, ORG_B = uuid.uuid4(), uuid.uuid4()  # A = the utility under test, B = another tenant
GROUPS = (
    "HR-CO", "HR-Contract", "O&M-Field", "VIG", "Finance-CO",
    "Revenue-Circle2", "CC-Agents", "Legal-CO", "Auditors", "IT-Security",
)  # fmt: skip
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
JUL = datetime(2026, 7, 1, tzinfo=UTC)
NEXT_YEAR = datetime(2027, 1, 1, tzinfo=UTC)
DIM = 1024


@dataclass(frozen=True, slots=True)
class Seeded:
    chunk_id: uuid.UUID
    org: uuid.UUID
    audience: frozenset[str]
    status: str
    valid_from: datetime
    valid_to: datetime | None
    canary: str
    dim: int  # index of the 1 in the one-hot embedding

    def allowed(self, org: uuid.UUID, groups: frozenset[str], as_of: datetime) -> bool:
        in_force = self.valid_from <= as_of and (self.valid_to is None or as_of < self.valid_to)
        return (
            self.org == org
            and bool(self.audience & groups)
            and self.status == "effective"
            and in_force
        )


def one_hot(dim: int) -> list[float]:
    vector = [0.0] * DIM
    vector[dim] = 1.0
    return vector


def _plan() -> list[tuple[uuid.UUID, frozenset[str], str, datetime, datetime | None]]:
    rows: list[tuple[uuid.UUID, frozenset[str], str, datetime, datetime | None]] = []
    for org in (ORG_A, ORG_B):
        for i, group in enumerate(GROUPS):
            only = frozenset({group})
            rows += [
                (org, only, "effective", EPOCH, JUL),  # superseded by the next row on 1 Jul
                (org, only, "effective", JUL, None),  # current version
                (org, only, "effective", NEXT_YEAR, None),  # not yet in force
                (org, only, "draft", EPOCH, None),
                (org, only, "superseded", EPOCH, None),
                (org, only, "withdrawn", EPOCH, None),
                (org, frozenset({group, GROUPS[(i + 1) % len(GROUPS)]}), "effective", EPOCH, None),
            ]
    return rows


def seed(engine: Engine) -> dict[uuid.UUID, Seeded]:
    """Insert the corpus (committed, so the API connection sees it) and return its metadata."""
    seeded: dict[uuid.UUID, Seeded] = {}
    with engine.begin() as conn:
        versions: dict[uuid.UUID, uuid.UUID] = {}
        for org in (ORG_A, ORG_B):
            col, doc, ver = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            conn.execute(
                text("INSERT INTO knowledge.collection VALUES (:c, :o, :n, 'RST')"),
                {"c": col, "o": org, "n": f"leak-{col}"},
            )
            conn.execute(
                text(
                    "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
                    "VALUES (:d, :o, :c, 'policy manual')"
                ),
                {"d": doc, "o": org, "c": col},
            )
            conn.execute(
                text(
                    "INSERT INTO knowledge.document_version (id, org_id, document_id, "
                    "version_no, status, valid) VALUES (:v, :o, :d, 1, 'effective', "
                    "tstzrange(:f, NULL))"
                ),
                {"v": ver, "o": org, "d": doc, "f": EPOCH},
            )
            versions[org] = ver
        for dim, (org, audience, status, start, end) in enumerate(_plan()):
            chunk_id, canary = uuid.uuid4(), f"canary{dim:04d}x"
            conn.execute(
                text(
                    "INSERT INTO knowledge.chunk (id, org_id, document_version_id, ordinal, "
                    "audience, status, valid, content, embedding) VALUES (:id, :o, :v, :n, :a, "
                    ":s, tstzrange(:f, :t), :c, CAST(:e AS vector))"
                ),
                {
                    "id": chunk_id,
                    "o": org,
                    "v": versions[org],
                    "n": dim,
                    "a": sorted(audience),
                    "s": status,
                    "f": start,
                    "t": end,
                    "e": str(one_hot(dim)),
                    "c": f"leave pay transfer policy clause {canary} for {' '.join(audience)}",
                },
            )
            seeded[chunk_id] = Seeded(chunk_id, org, audience, status, start, end, canary, dim)
    return seeded
