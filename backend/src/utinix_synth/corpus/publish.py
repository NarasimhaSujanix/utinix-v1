"""Publish the synthetic corpus into the Utinix dev database (Vault's knowledge tables).

    await publish(build_world(), cortex)   # cortex: any EmbedderPort, e.g. VLLMCortex

Idempotent. Each document version's content hash (title, audience, dates, chunk text) is kept in
``db.RUNTIME/synth-corpus.json`` with the version id it was published as; a version whose hash is
unchanged and whose version id is still live in the database is skipped.

A changed document is republished at its declared dates. A new version whose date is after the
version in force is simply added (Vault closes the old one). Otherwise the document's published
versions are retired with Vault's ``withdrawn`` status (rows are kept, never deleted; retrieval
reads only ``effective`` rows) and every version is published again in order. Documents that
left the corpus (``RETIRED_KEYS``) are withdrawn the same way. Then ``db.RUNTIME/sources.json``
(the dev API's title manifest) is merged: existing entries, such as the dev samples, are kept.

Audiences are published exactly as the documents state them.

Dev only. Logs counts and keys, never document text.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.cortex.ports import EmbedderPort
from utinix.vault.api import create_chunk_repository, create_engine
from utinix.vault.ports import NewChunk
from utinix_synth import db
from utinix_synth.corpus.answers import answer_keys
from utinix_synth.corpus.chunker import Chunk, chunk_document
from utinix_synth.corpus.model import COLLECTIONS, Document
from utinix_synth.corpus.registry import build_documents, lineages
from utinix_synth.world import World
from utinix_synth.world.config import IST, ORG_ID

__all__ = ["EMBED_BATCH", "answer_keys", "audience_groups", "content_hash", "publish"]

EMBED_BATCH = 32
STATE_FILE = "synth-corpus.json"
MANIFEST_FILE = "sources.json"
# Documents published by earlier corpus versions and since replaced: the two tariff orders were
# separate documents before they became versions of "tariff-order".
RETIRED_KEYS = ("tariff-order-2025-26", "tariff-order-2026-27")
_log = logging.getLogger("utinix_synth.corpus")


@dataclass(frozen=True, slots=True)
class _Published:
    version: int
    sha256: str
    version_id: str
    title: str


def audience_groups(doc: Document) -> frozenset[str]:
    """The groups a document's chunks are published to: exactly its stated audience."""
    return frozenset(doc.audience)


def content_hash(doc: Document, chunks: Sequence[Chunk]) -> str:
    payload = {
        "title": doc.title,
        "collection": doc.collection,
        "audience": sorted(audience_groups(doc)),
        "effective_from": doc.effective_from.isoformat(),
        "language": doc.language,
        "chunks": [[c.clause_key, c.content] for c in chunks],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def _dsn() -> str:
    dsn = db.utinix_admin_dsn()
    return dsn.replace("postgresql://", "postgresql+psycopg://", 1)


def _read_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    loaded: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    return {str(k): v for k, v in cast("dict[object, object]", loaded).items()}


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)
    os.replace(tmp, path)


def _load_state(path: Path) -> dict[str, list[_Published]]:
    state: dict[str, list[_Published]] = {}
    for key, entries in _read_json(path).items():
        if not isinstance(entries, list):
            raise ValueError(f"{path.name}: {key} is not a list")
        state[key] = [_entry(e) for e in cast("list[object]", entries)]
    return state


def _entry(raw: object) -> _Published:
    if not isinstance(raw, dict):
        raise ValueError("state entry is not an object")
    item = {str(k): v for k, v in cast("dict[object, object]", raw).items()}
    version, sha, vid, title = (item.get(k) for k in ("version", "sha256", "version_id", "title"))
    if not (isinstance(version, int) and isinstance(sha, str) and isinstance(vid, str)):
        raise ValueError("state entry is missing version, sha256 or version_id")
    return _Published(version, sha, vid, title if isinstance(title, str) else "")


async def _ensure_collections(engine: AsyncEngine, world: World, docs: list[Document]) -> None:
    async with engine.begin() as conn:
        for name in sorted({d.collection for d in docs}):
            privacy, description = COLLECTIONS[name]
            audience = sorted({g for d in docs if d.collection == name for g in d.audience})
            await conn.execute(
                text(
                    "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                    "description, default_audience) VALUES (:id, :org, :name, :p, :d, :a) "
                    "ON CONFLICT (id) DO UPDATE SET privacy_class = EXCLUDED.privacy_class, "
                    "description = EXCLUDED.description, "
                    "default_audience = EXCLUDED.default_audience"
                ),
                {"id": world.config.uid("collection", name), "org": ORG_ID, "name": name,
                 "p": privacy, "d": description, "a": audience},
            )  # fmt: skip


async def _ensure_document(engine: AsyncEngine, world: World, doc: Document) -> uuid.UUID:
    document_id = world.config.uid("document", doc.key)
    ref = f"utinix_synth/corpus/{'docs/' + doc.source if doc.origin == 'file' else doc.source}"
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO knowledge.document (id, org_id, collection_id, title, external_ref) "
                "VALUES (:id, :org, :c, :t, :ref) ON CONFLICT (id) DO UPDATE SET "
                "title = EXCLUDED.title, collection_id = EXCLUDED.collection_id, "
                "external_ref = EXCLUDED.external_ref"
            ),
            {"id": document_id, "org": ORG_ID, "c": world.config.uid("collection", doc.collection),
             "t": doc.title, "ref": ref},
        )  # fmt: skip
    return document_id


async def _versions(
    engine: AsyncEngine, document_id: uuid.UUID
) -> tuple[set[str], datetime | None]:
    """Live (not withdrawn) version ids of the document, and when the version in force started."""
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT id, lower(valid) AS starts, upper_inf(valid) AS open "
                "FROM knowledge.document_version WHERE document_id = :d AND status = 'effective'"
            ),
            {"d": document_id},
        )
        found = rows.all()
    starts = [r.starts for r in found if r.open]
    return {str(r.id) for r in found}, (starts[0] if starts else None)


async def _embed(embedder: EmbedderPort, texts: list[str]) -> list[tuple[float, ...]]:
    vectors: list[tuple[float, ...]] = []
    for i in range(0, len(texts), EMBED_BATCH):
        vectors += await embedder.embed(texts[i : i + EMBED_BATCH], kind="document")
    if len(vectors) != len(texts):
        raise RuntimeError("the embedder returned a different number of vectors")
    return vectors


async def _withdraw(engine: AsyncEngine, document_id: uuid.UUID) -> int:
    """Retire every live version of a document with Vault's ``withdrawn`` status. No deletes."""
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(ORG_ID)})
        versions = await conn.execute(
            text(
                "UPDATE knowledge.document_version SET status = 'withdrawn' "
                "WHERE document_id = :d AND status = 'effective' RETURNING id"
            ),
            {"d": document_id},
        )
        ids = [r.id for r in versions.all()]
        await conn.execute(
            text(
                "UPDATE knowledge.clause SET status = 'withdrawn' "
                "WHERE document_id = :d AND status = 'effective'"
            ),
            {"d": document_id},
        )
        await conn.execute(
            text(
                "UPDATE knowledge.chunk SET status = 'withdrawn' WHERE status = 'effective' "
                "AND document_version_id IN (SELECT id FROM knowledge.document_version "
                "WHERE document_id = :d)"
            ),
            {"d": document_id},
        )
    return len(ids)


def _start(doc: Document) -> datetime:
    return datetime.combine(doc.effective_from, time.min, IST)


async def _publish_version(
    engine: AsyncEngine, embedder: EmbedderPort, document_id: uuid.UUID, doc: Document
) -> tuple[_Published, int]:
    chunks = chunk_document(doc)
    digest = content_hash(doc, chunks)
    vectors = await _embed(embedder, [c.content for c in chunks])
    groups = audience_groups(doc)
    new_chunks = [
        NewChunk(content=c.content, embedding=v, audience=groups, clause_key=c.clause_key)
        for c, v in zip(chunks, vectors, strict=True)
    ]
    repo = create_chunk_repository(engine)
    version_id = await repo.publish_version(ORG_ID, document_id, new_chunks, _start(doc))
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE knowledge.document_version SET sha256 = :h WHERE id = :v"),
            {"h": digest, "v": version_id},
        )
    _log.info(
        "synth.corpus.version_published",
        extra={"document": doc.key, "version": doc.version, "chunks": len(new_chunks)},
    )
    return _Published(doc.version, digest, str(version_id), doc.title), len(new_chunks)


async def publish(world: World, embedder: EmbedderPort) -> dict[str, int]:
    """Publish every document version not yet published; returns counts."""
    docs = build_documents(world)
    state_path, manifest_path = db.RUNTIME / STATE_FILE, db.RUNTIME / MANIFEST_FILE
    state = _load_state(state_path)
    manifest = _read_json(manifest_path)
    stats: Counter[str] = Counter(documents=len(lineages(docs)), versions=len(docs))
    stats.update(versions_published=0, versions_skipped=0, chunks_published=0)
    stats.update(versions_withdrawn=0)
    engine = create_engine(_dsn())
    try:
        await _ensure_collections(engine, world, docs)
        for key in RETIRED_KEYS:
            stats["versions_withdrawn"] += await _withdraw(
                engine, world.config.uid("document", key)
            )
            state.pop(key, None)
        for key, versions in lineages(docs).items():
            document_id = await _ensure_document(engine, world, versions[-1])
            live, in_force_since = await _versions(engine, document_id)
            done = {p.version: p for p in state.get(key, [])}
            unchanged = 0  # leading versions already published with the same content
            for doc in versions:
                prior = done.get(doc.version)
                digest = content_hash(doc, chunk_document(doc))
                if prior is None or prior.sha256 != digest or prior.version_id not in live:
                    break
                unchanged += 1
            kept = [done[d.version] for d in versions[:unchanged]]
            todo = versions[unchanged:]
            appendable = in_force_since is None or (
                bool(todo) and _start(todo[0]) > in_force_since and unchanged == len(live)
            )
            if todo and not appendable:
                stats["versions_withdrawn"] += await _withdraw(engine, document_id)
                kept, todo = [], versions
            stats["versions_skipped"] += len(kept)
            for doc in todo:
                published, n_chunks = await _publish_version(engine, embedder, document_id, doc)
                kept.append(published)
                stats["versions_published"] += 1
                stats["chunks_published"] += n_chunks
            for p in kept:
                manifest[p.version_id] = {"document_id": str(document_id), "title": p.title}
            state[key] = kept
            _write_json(state_path, {k: [_as_json(p) for p in v] for k, v in state.items()})
        _write_json(manifest_path, manifest)
    finally:
        await engine.dispose()
    return dict(stats)


def _as_json(p: _Published) -> dict[str, object]:
    return {"version": p.version, "sha256": p.sha256, "version_id": p.version_id, "title": p.title}
