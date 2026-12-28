"""Dev-only: recall@20 of the golden retrieval cases, through the real Lens and Vault path.

Every version of the synthetic corpus is stored, scanned clean, queued and ingested by the Lens
worker code into a throwaway Postgres (Testcontainers, never an existing server). Each case is
then searched as its asker, on its date, the way ``api.wiring.VaultRetriever`` does it: embed the
question, ``retrieval.search_chunks`` for 20 passages, rerank to 6. No answer model is called.

It needs Docker and the two Forge models of ``deploy/cortex/catalogue.yaml``::

    export UTINIX_CORTEX_URL_EMBED=http://127.0.0.1:18001
    export UTINIX_CORTEX_URL_RERANK=http://127.0.0.1:18002
    uv run python scripts/retrieval_recall.py [--documents DIR] [--distractors DIR] [--out DIR]

``--documents`` holds the corpus as files named ``<document>@<version>.<ext>`` (PDF, DOCX, ...), to
measure a format; by default each document is ingested as Markdown. ``--distractors`` adds every
file below a folder to the index as one more all-staff document, so that 20 passages are a small
part of it; those files are only counted, never named or quoted in the output. The gate number is
recall@20 of all cases that have an answer; it is printed next to the target in
``evals/gates.yaml``.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import os
import sys
import tempfile
import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path

import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer

from utinix.api.lens_adapters import IST, CortexOcr, build_worker_deps
from utinix.api.wiring import EVIDENCE_N, RETRIEVE_K
from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.cortex.ocr import HttpOcrReader
from utinix.lens.api import run_pending_job
from utinix.vault import api as vault
from utinix.vault.ports import NewIngestionJob, RetrievalScope
from utinix_server.parser_registry import ocr_service_url, worker_ocr, worker_parsers
from utinix_synth.corpus.model import Document
from utinix_synth.corpus.registry import build_documents, lineages
from utinix_synth.recall import (
    Case,
    Clause,
    Passage,
    corpus_clauses,
    evidence,
    leaked,
    load_cases,
    problems,
    rank_of,
    recall,
)
from utinix_synth.world import build_world

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
PG_IMAGE = os.environ.get("UTINIX_TEST_PG_IMAGE", "pgvector/pgvector:0.8.7-pg17")
DISTRACTOR = "distractor-"
# In force on every case's date. Without dates a file is valid from today, which no case searches.
ALWAYS = (date(2000, 1, 1), date(2099, 12, 31))
LOGINS = {"api": "utinix_api", "worker": "utinix_worker"}


@dataclass
class Score:
    case: Case
    ranks: list[int | None]  # per gold clause, in the 20 searched passages
    evidence_ranks: list[int | None]  # per gold clause, in the 6 passages the model would see
    indexed: list[bool]  # per gold clause: does any stored passage hold its evidence?
    leaks: list[str]


@dataclass
class Index:
    passages: list[Passage] = field(default_factory=list[Passage])
    versions: dict[uuid.UUID, str] = field(default_factory=dict[uuid.UUID, str])
    outcomes: Counter[str] = field(default_factory=Counter[str])
    missing: list[str] = field(default_factory=list[str])  # corpus documents that did not go in
    distractors: int = 0  # passages in force on every case's date


@dataclass(frozen=True)
class Upload:
    """One file to publish. A distractor's `ref` is no corpus document, so it can only push out."""

    ref: str
    family: str
    collection: uuid.UUID
    payload: bytes
    ext: str
    effective_from: date | None = None
    effective_to: date | None = None


@dataclass(frozen=True)
class Harness:
    """What one run talks to."""

    admin: Engine
    urls: dict[str, str]
    org: uuid.UUID
    cortex: VLLMCortex


def _markdown(doc: Document) -> bytes:
    parts = (f"# {doc.title}", doc.in_force or "", doc.body)
    return "\n\n".join(p for p in parts if p).encode()


def _files(docs: Sequence[Document], folder: Path | None) -> dict[str, tuple[bytes, str]]:
    if folder is None:
        return {doc.ref: (_markdown(doc), "md") for doc in docs}
    found = {p.stem: p for p in folder.iterdir() if p.is_file()}
    missing = [doc.ref for doc in docs if doc.ref not in found]
    if missing:
        raise SystemExit(f"{len(missing)} documents have no file, first: {missing[0]}")
    return {d.ref: (found[d.ref].read_bytes(), found[d.ref].suffix[1:].lower()) for d in docs}


def _migrated(url: str) -> tuple[Engine, dict[str, str]]:
    """The schema at head, and one login per role with that role's privileges only."""
    engine = create_engine(url)
    config = Config(str(BACKEND / "alembic.ini"))
    secret = uuid.uuid4().hex
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        for login, role in LOGINS.items():
            conn.execute(
                text(f"CREATE ROLE recall_{login} LOGIN PASSWORD '{secret}' IN ROLE {role}")
            )
    base = make_url(url)
    urls = {
        name: base.set(username=f"recall_{name}", password=secret).render_as_string(
            hide_password=False
        )
        for name in LOGINS
    }
    return engine, urls


def _collections(admin: Engine, org: uuid.UUID, docs: Sequence[Document]) -> dict[str, uuid.UUID]:
    """One collection per audience: a published document takes its collection's audience."""
    ids: dict[tuple[str, ...], uuid.UUID] = {}
    with admin.begin() as conn:
        for doc in docs:
            audience = tuple(sorted(doc.audience))
            if audience not in ids:
                ids[audience] = uuid.uuid4()
                conn.execute(
                    text(
                        "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                        "default_audience) VALUES (:c, :o, :n, 'ORG', :a)"
                    ),
                    {"c": ids[audience], "o": org, "n": "+".join(audience), "a": list(audience)},
                )
    return {doc.ref: ids[tuple(sorted(doc.audience))] for doc in docs}


def _uploads(
    harness: Harness,
    docs: Sequence[Document],
    files: dict[str, tuple[bytes, str]],
    distractors: Path | None,
) -> list[Upload]:
    collections = _collections(harness.admin, harness.org, docs)
    ends = {
        doc.ref: later.effective_from - timedelta(days=1)
        for versions in lineages(list(docs)).values()
        for doc, later in pairwise(versions)
    }
    uploads = [
        Upload(d.ref, d.key, collections[d.ref], *files[d.ref], d.effective_from, ends.get(d.ref))
        for d in docs
    ]
    if distractors is not None:
        shared = next(collections[d.ref] for d in docs if d.audience == ("all-staff",))
        found = sorted(p for p in distractors.rglob("*") if p.is_file())
        unique = {hashlib.sha256(p.read_bytes()).hexdigest(): p for p in found}
        uploads += [
            Upload(
                f"{DISTRACTOR}{n}",
                f"{DISTRACTOR}{n}",
                shared,
                p.read_bytes(),
                p.suffix[1:],
                *ALWAYS,
            )
            for n, p in enumerate(unique.values(), start=1)
        ]
    return uploads


async def _ingest(harness: Harness, uploads: Sequence[Upload], days: Sequence[date]) -> Index:
    urls, org = harness.urls, harness.org
    index = Index()
    api, worker = vault.create_engine(urls["api"]), vault.create_engine(urls["worker"])
    parsers = worker_parsers(os.environ)
    ocr_url = ocr_service_url(os.environ)
    reader = None if ocr_url is None else HttpOcrReader(ocr_url)
    ocr = None if reader is None else worker_ocr(os.environ, CortexOcr(reader))
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        intake = vault.create_ingestion_queue(api, org, ("knowledge_owner",))
        deps = build_worker_deps(
            org_id=org,
            worker="recall",
            queue=vault.create_ingestion_queue(worker, org),
            intake=vault.create_knowledge_intake(worker, org),
            chunks=vault.create_chunk_repository(worker),
            objects=vault.create_object_store(worker, org, root),
            embedder=harness.cortex,
            registry=parsers.registry,
            ocr=None if ocr is None else ocr.deps,
            held=vault.create_held_versions(worker),
        )
        try:
            for upload in uploads:
                object_id = await vault.create_object_store(api, org, root).put(
                    upload.payload, mime="application/octet-stream", privacy_class="ORG"
                )
                scanner = vault.create_object_store_from_env(
                    worker, org, {}, root, roles=("scanner",)
                )
                await scanner.record_verdict(
                    object_id, "clean", move_to="ut-documents", engine="recall-harness"
                )
                queued = await intake.create(
                    NewIngestionJob(
                        collection_id=upload.collection,
                        object_id=object_id,
                        idempotency_key=upload.ref,
                        request_fingerprint=hashlib.sha256(upload.payload).hexdigest(),
                        doc_family_id=upload.family,
                        source_ext=upload.ext.lower(),
                        effective_from=upload.effective_from,
                        effective_to=upload.effective_to,
                    )
                )
                job = await run_pending_job(deps)
                if job is None or job.job_id != str(queued.id):
                    raise SystemExit(f"{upload.ref}: the worker did not claim the job just queued")
                code = job.failure.detail_code if job.failure else ""
                index.outcomes[f"{job.state.value} {code}".strip()] += 1
                done = await intake.get(queued.id)
                if done is None or done.document_version_id is None:
                    sys.stderr.write(f"not indexed: {upload.ref} ({job.state.value} {code})\n")
                    if not upload.ref.startswith(DISTRACTOR):
                        index.missing.append(upload.ref)
                    continue
                index.versions[done.document_version_id] = upload.ref
        finally:
            await asyncio.to_thread(parsers.close)
            if ocr is not None:
                await asyncio.to_thread(ocr.close)
            if reader is not None:
                await reader.aclose()
            await api.dispose()
            await worker.dispose()
    with harness.admin.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT document_version_id, content, breadcrumb, "
                "valid @> CAST(:first AS timestamptz) AND valid @> CAST(:last AS timestamptz) "
                "FROM knowledge.chunk WHERE org_id = :o AND status = 'effective'"
            ),
            {"o": org, "first": _search_time(min(days)), "last": _search_time(max(days))},
        ).all()
    index.passages = [Passage(index.versions[r[0]], r[1], tuple(r[2])) for r in rows]
    index.distractors = sum(r[3] and index.versions[r[0]].startswith(DISTRACTOR) for r in rows)
    return index


def _search_time(day: date) -> datetime:
    return datetime.combine(day, time.max, tzinfo=IST)


async def _search(  # noqa: PLR0913 - what one search run needs
    harness: Harness,
    docs: Sequence[Document],
    cases: Sequence[Case],
    clauses: dict[str, Clause],
    index: Index,
    *,
    shift: int = 0,
) -> list[Score]:
    """Search every case. A `shift` asks each case another case's question: the control run."""
    cortex = harness.cortex
    engine = vault.create_engine(harness.urls["api"])
    retrieval = vault.create_retrieval(engine)
    scores: list[Score] = []
    try:
        for number, case in enumerate(cases):
            question = cases[(number + shift) % len(cases)].question
            [vector] = await cortex.embed([question], kind="query")
            hits = await retrieval.retrieve(
                RetrievalScope(org_id=harness.org, groups=case.groups),
                question,
                vector,
                _search_time(case.as_of),
                k=RETRIEVE_K,
            )
            if not hits:
                raise SystemExit(f"{case.id}: the search returned nothing (it fails closed)")
            passages = [
                Passage(index.versions[h.document_version_id], h.content, h.breadcrumb)
                for h in hits
            ]
            kept = await cortex.rerank(question, [h.content for h in hits], top_n=EVIDENCE_N)
            top = [passages[hit.index] for hit in kept]
            proof = evidence(case, clauses)
            scores.append(
                Score(
                    case,
                    [rank_of(ref, clauses[ref], points, passages) for ref, points in proof.items()],
                    [rank_of(ref, clauses[ref], points, top) for ref, points in proof.items()],
                    [
                        rank_of(ref, clauses[ref], pts, index.passages) is not None
                        for ref, pts in proof.items()
                    ],
                    leaked(case, passages, docs),
                )
            )
    finally:
        await engine.dispose()
    return scores


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def report(scores: Sequence[Score], control: Sequence[Score], index: Index, target: float) -> str:
    asked = [s for s in scores if s.case.gold]
    r20 = _mean([recall(s.ranks, RETRIEVE_K) for s in asked])
    chance = _mean([recall(s.ranks, RETRIEVE_K) for s in control if s.case.gold])
    verdict = "met" if r20 >= target else "NOT met"
    if index.missing:
        verdict = f"INCOMPLETE: {len(index.missing)} corpus documents are not in the index"
    lines = [
        f"documents: {sum(index.outcomes.values())} ({dict(index.outcomes)}), "
        f"passages: {len(index.passages)}, of which "
        f"{sum(p.ref.startswith(DISTRACTOR) for p in index.passages)} from distractors "
        f"({index.distractors} of them in force on every case's date)",
        f"control, each case asked another case's question: recall@20 {chance:.4f}",
        f"recall@20: {r20:.4f} over {len(asked)} cases (P0 target {target:.2f}: {verdict})",
        f"a document the asker may not read, or that was not in force, came back in: "
        f"{sum(bool(s.leaks) for s in scores)} of {len(scores)} cases",
        *(
            f"- {name}: {sum(bool(s.leaks) for s in scores if s.case.stratum == name)} of {count}"
            for name, count in sorted(Counter(s.case.stratum for s in scores).items())
        ),
        "",
        "| Group | Cases | recall@1 | recall@5 | recall@20 | in the 6 after rerank |",
        "|---|---|---|---|---|---|",
    ]
    groups: dict[str, list[Score]] = defaultdict(list)
    for s in asked:
        groups["all"].append(s)
        groups[f"family {s.case.id.rpartition('-')[0]}"].append(s)
        groups[f"language {s.case.lang}"].append(s)
        groups[f"stratum {s.case.stratum}"].append(s)
    for name, members in groups.items():
        cells = [_mean([recall(s.ranks, k) for s in members]) for k in (1, 5, RETRIEVE_K)]
        cells.append(_mean([recall(s.evidence_ranks, EVIDENCE_N) for s in members]))
        lines.append(f"| {name} | {len(members)} | " + " | ".join(f"{c:.3f}" for c in cells) + " |")
    lines += ["", "Gold clauses not found:"]
    for s in asked:
        for ref, rank, after, stored in zip(
            s.case.gold, s.ranks, s.evidence_ranks, s.indexed, strict=True
        ):
            if rank is None or after is None:
                where = "not in the index" if not stored else f"search rank {rank or '> 20'}"
                lines.append(
                    f"- {s.case.id} [{s.case.lang}] {ref}: {where}, "
                    f"{'dropped by' if after is None else 'kept by'} the rerank"
                )
    return "\n".join(lines) + "\n"


def _write(out: Path, summary: str, scores: Sequence[Score]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(summary, encoding="utf-8")
    with (out / "cases.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "lang", "stratum", "question", "gold", "rank", "rerank", "leaks"])
        for s in scores:
            writer.writerow(
                [s.case.id, s.case.lang, s.case.stratum, s.case.question,
                 " ".join(s.case.gold), s.ranks, s.evidence_ranks, " ".join(s.leaks)]
            )  # fmt: skip


async def run(documents: Path | None, distractors: Path | None, out: Path | None) -> str:
    docs = build_documents(build_world())
    clauses = corpus_clauses(docs)
    cases = load_cases(REPO / "evals/golden")
    unsound = [f"{c.id}: {p}" for c in cases for p in problems(c, docs, clauses)]
    if unsound:
        raise SystemExit("\n".join(unsound))
    files = _files(docs, documents)
    gates = yaml.safe_load((REPO / "evals/gates.yaml").read_text(encoding="utf-8"))
    cortex = VLLMCortex(load_catalogue(REPO / "deploy/cortex/catalogue.yaml"))
    try:
        with PostgresContainer(PG_IMAGE, driver="psycopg") as container:
            admin, urls = await asyncio.to_thread(_migrated, container.get_connection_url())
            try:
                harness = Harness(admin, urls, uuid.uuid4(), cortex)
                uploads = _uploads(harness, docs, files, distractors)
                index = await _ingest(harness, uploads, [c.as_of for c in cases])
                scores = await _search(harness, docs, cases, clauses, index)
                half = len(cases) // 2
                control = await _search(harness, docs, cases, clauses, index, shift=half)
            finally:
                admin.dispose()
    finally:
        await cortex.aclose()
    summary = report(scores, control, index, float(gates["phases"]["P0"]["recall_at_20"]))
    if out is not None:
        await asyncio.to_thread(_write, out, summary, scores)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="recall@20 of the golden retrieval cases")
    parser.add_argument("--documents", type=Path, help="corpus files named <document>@<version>")
    parser.add_argument("--distractors", type=Path, help="folder of unrelated files to add")
    parser.add_argument("--out", type=Path, help="folder for summary.md and cases.csv")
    args = parser.parse_args()
    # psycopg's async mode needs a selector loop (Windows defaults to proactor).
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        sys.stdout.write(runner.run(run(args.documents, args.distractors, args.out)))


if __name__ == "__main__":
    main()
