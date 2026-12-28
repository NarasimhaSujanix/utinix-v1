"""Dev-only smoke harness: run a folder of real files through the whole Lens ingestion path.

This is a developer tool and a composition root, like ``utinix_server``. It is not shipped and
is not part of the ``utinix`` package. It needs no database and no model server: the stores,
the audit and the embedder are the Lens fakes, the masker is the real Shield view
(``ShieldMask``) and the parsers are the real sandboxed ones (``worker_parsers``).

Each file goes through ONE ``ingest_object`` call. A ``StageObserver`` (Lens's optional hook for
dev tooling) receives each stage's real output and timing, so the files written here and the
outcome always agree with the production path.

Privacy (I-1, I-6): the input folder is real data. The output must never be committed, pushed or
shared, so ``--out`` may not point into the repository except under ``<repo>/narasimha/`` (which
is git-ignored). Raw stage dumps (``01_extracted.txt``, ``02_normalized.txt``) hold UNMASKED
text and are written only with ``--raw``. Logs carry counts and codes only; file names appear
only inside the output folder.

Known gap: Shield's key-based masking (S4) is not built, so values in keyed CSV/JSON columns
may appear unmasked in ``03_masked.txt`` and ``04_chunks.txt``. Never share the output.

Usage (from ``backend/``)::

    uv run python scripts/lens_smoke.py <folder> [--out DIR] [--raw] [--limit N] [--only GLOB]
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import logging
import math
import os
import re
import statistics
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from utinix.api.lens_adapters import ShieldMask
from utinix.lens.api import (
    Chunk,
    IngestionDeps,
    IngestionJob,
    MaskedDocument,
    ParsedDocument,
    StageObserver,
    ingest_object,
)
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeObjectStore,
)
from utinix.lens.internal.detect import DetectedType
from utinix.pulse import METRICS
from utinix_server.parser_registry import WorkerParsers, worker_parsers

_log = logging.getLogger("utinix.scripts.lens_smoke")

STAGES: Final = (
    "detect",
    "extract",
    "quality",
    "normalize",
    "injection",
    "mask",
    "chunk",
    "embed",
    "store",
)
EXTRAPOLATE_DOCS: Final = 10_000
REPO_ROOT: Final = Path(__file__).resolve().parents[2]
DEFAULT_OUT: Final = REPO_ROOT / "narasimha" / "lens_smoke_out"
_UNMASKED_GAP: Final = (
    "WARNING: keyed CSV/JSON column values may appear unmasked until Shield S4 lands. "
    "This output is real data: never share, commit or publish it."
)


class OutputRefused(Exception):
    """``--out`` is inside the repository but outside ``<repo>/narasimha/``."""


def check_out(out: Path, repo_root: Path = REPO_ROOT) -> Path:
    """Resolve ``out``; refuse a place inside the repo that git could track."""
    resolved = out.resolve()
    root = repo_root.resolve()
    if resolved.is_relative_to(root) and not resolved.is_relative_to(root / "narasimha"):
        raise OutputRefused
    return resolved


class Collector:
    """The ``StageObserver`` for one file: keeps timings and the artefacts the outputs need."""

    def __init__(self) -> None:
        self.stage_ms: dict[str, float] = {}
        self.media_type = ""
        self.extractor = ""
        self.last_stage = ""
        self.parsed: ParsedDocument | None = None
        self.normalized: ParsedDocument | None = None
        self.masked: MaskedDocument | None = None
        self.chunks: tuple[Chunk, ...] = ()

    def on_stage(self, name: str, seconds: float, artefact: object) -> None:
        self.stage_ms[name] = seconds * 1000.0
        self.last_stage = name
        if name == "detect" and isinstance(artefact, DetectedType):
            self.media_type = artefact.media_type
        elif name == "extract" and isinstance(artefact, tuple):
            document, parser = artefact  # pyright: ignore[reportUnknownVariableType] - checked below
            if isinstance(document, ParsedDocument) and isinstance(parser, str):
                self.parsed, self.extractor = document, parser
        elif name == "normalize" and isinstance(artefact, ParsedDocument):
            self.normalized = artefact
        elif name == "mask" and isinstance(artefact, MaskedDocument):
            self.masked = artefact
        elif name == "chunk" and isinstance(artefact, tuple):
            self.chunks = tuple(c for c in artefact if isinstance(c, Chunk))  # pyright: ignore[reportUnknownVariableType] - filtered by isinstance

    @property
    def pages(self) -> int:
        doc = self.normalized or self.parsed
        return 0 if doc is None else len(doc.pages) or doc.meta.page_count or 0


_: StageObserver = Collector()  # the collector satisfies Lens's observer port


@dataclass(frozen=True, slots=True)
class Row:
    """One summary row; also what the throughput report is computed from."""

    name: str
    media_type: str = ""
    size: int = 0
    pages: int = 0
    chunks: int = 0
    redactions: int = 0
    state: str = ""
    reason: str = ""
    detail: str = ""
    extractor: str = ""
    sandboxed: bool = False
    flags: str = ""
    last_stage: str = ""
    ingest_ms: float = 0.0
    stage_ms: Mapping[str, float] = field(default_factory=dict[str, float])

    def csv(self) -> list[str]:
        return [
            self.name,
            self.media_type,
            str(self.size),
            str(self.pages),
            str(self.chunks),
            str(self.redactions),
            self.state,
            self.reason,
            self.detail,
            self.extractor,
            self.flags,
            self.last_stage,
            f"{self.ingest_ms:.1f}",
            *(f"{self.stage_ms[s]:.1f}" if s in self.stage_ms else "" for s in STAGES),
        ]


HEADER: Final = [
    "file",
    "media_type",
    "bytes",
    "pages",
    "chunks",
    "redactions",
    "state",
    "failure_reason",
    "detail_code",
    "extractor",
    "injection_flags",
    "last_stage_done",
    "ingest_ms",
    *(f"ms_{stage}" for stage in STAGES),
]


def _read(path: Path) -> bytes:
    return path.read_bytes()


def _blocks_text(document: ParsedDocument | MaskedDocument, banner: str = "") -> str:
    parts: list[str] = [banner] if banner else []
    for block in document.blocks:
        crumb = " > ".join(block.path)
        boxes = getattr(block, "boxes", None)  # page boxes, once Lens carries them
        extra = f" boxes={boxes!r}" if boxes else ""
        parts.append(f"[{block.kind.value} page={block.page} path={crumb}{extra}]\n{block.text}\n")
    return "\n".join(parts)


def _chunks_text(chunks: Sequence[Chunk]) -> str:
    parts = [
        f"#{c.ordinal} page={c.page} breadcrumb={' > '.join(c.breadcrumb)} "
        f"span={c.span.start}-{c.span.end} flags={','.join(c.flags or ())}\n{c.text}\n"
        for c in chunks
    ]
    return f"{_UNMASKED_GAP}\n\n" + "\n---\n".join(parts)


def _safe(relative: str, index: int) -> str:
    return f"{index:04d}_{re.sub(r'[^A-Za-z0-9._-]', '_', relative)[:100]}"


def _write_outputs(folder: Path, seen: Collector, row: Row, *, raw: bool) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if raw and seen.parsed is not None:
        (folder / "01_extracted.txt").write_text(_blocks_text(seen.parsed), encoding="utf-8")
    if raw and seen.normalized is not None:
        (folder / "02_normalized.txt").write_text(_blocks_text(seen.normalized), encoding="utf-8")
    if seen.masked is not None:
        banner = f"{_UNMASKED_GAP}\n"
        (folder / "03_masked.txt").write_text(_blocks_text(seen.masked, banner), encoding="utf-8")
    if seen.chunks:
        (folder / "04_chunks.txt").write_text(_chunks_text(seen.chunks), encoding="utf-8")
    lines = [
        f"state: {row.state}",
        f"failure_reason: {row.reason}",
        f"detail_code: {row.detail}",
        f"extractor: {row.extractor}",
        f"injection_flags: {row.flags}",
        f"last_stage_done: {row.last_stage}",
        f"media_type: {row.media_type}",
        f"chunks: {row.chunks}",
        f"redactions: {row.redactions}",
        f"note: {_UNMASKED_GAP}",
    ]
    (folder / "outcome.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


async def _ingest(parsers: WorkerParsers, path: Path, relative: str) -> tuple[Row, Collector]:
    payload = await asyncio.to_thread(_read, path)
    seen, audit = Collector(), FakeAudit()
    deps = IngestionDeps(
        objects=FakeObjectStore({"obj": payload}),
        mask=ShieldMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=audit,
        registry=parsers.registry,
        observer=seen,
    )
    job = IngestionJob(job_id="smoke", collection_id="smoke", object_ref="obj", filename=path.name)
    started = time.perf_counter()
    done = await ingest_object(deps, job)
    ingest_ms = (time.perf_counter() - started) * 1000.0
    failure = done.failure
    sandboxed = seen.extractor in {sb.parser_name for sb in parsers.sandboxes}
    row = Row(
        name=relative,
        media_type=seen.media_type,
        size=len(payload),
        pages=seen.pages,
        chunks=done.chunk_count,
        redactions=audit.events[-1].redaction_count if audit.events else 0,
        state=done.state.value,
        reason=failure.reason.value if failure else "",
        detail=failure.detail_code if failure else "",
        extractor=seen.extractor,
        sandboxed=sandboxed,
        flags=",".join(sorted({f for chunk in seen.chunks for f in chunk.flags or ()})),
        last_stage=seen.last_stage,
        ingest_ms=ingest_ms,
        stage_ms=dict(seen.stage_ms),
    )
    return row, seen


async def _one(  # noqa: PLR0913 - one file's fixed inputs
    parsers: WorkerParsers, path: Path, relative: str, index: int, out: Path, *, raw: bool
) -> Row:
    try:
        row, seen = await _ingest(parsers, path, relative)
        _write_outputs(out / _safe(relative, index), seen, row, raw=raw)
    except Exception as error:  # noqa: BLE001 - per-file isolation in a dev harness: the class
        # name is recorded as this file's outcome (never the message or path), not swallowed
        row = Row(name=relative, state="harness_error", detail=type(error).__name__)
        _write_outputs(out / _safe(relative, index), Collector(), row, raw=raw)
    return row


def _list_files(source: Path, only: str, limit: int | None) -> list[Path]:
    found: list[Path] = []
    for path in source.rglob(only):
        parts = path.relative_to(source).parts
        if path.is_symlink() or any(part.startswith(".") for part in parts) or not path.is_file():
            continue
        found.append(path)
    found.sort()
    return found if limit is None else found[:limit]


def _pct(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def _peak_rss_mb() -> tuple[str, str]:
    """Peak RSS of this process and of its reaped children, in MiB; 'n/a' where unmeasurable."""
    if sys.platform == "win32":
        return "n/a", "n/a"
    import resource  # noqa: PLC0415 - unavailable on Windows, so imported only here

    scale = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0  # bytes on macOS, KiB on Linux
    own = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale
    child = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / scale
    return f"{own:.0f}", f"{child:.0f}"


def _rates(label: str, rows: Sequence[Row]) -> str:
    seconds = sum(r.ingest_ms for r in rows) / 1000.0 or 1e-9
    mb = sum(r.size for r in rows) / (1024 * 1024)
    return (
        f"{label} ({len(rows)} files): files/s {len(rows) / seconds:.2f}  "
        f"pages/s {sum(r.pages for r in rows) / seconds:.2f}  MB/s {mb / seconds:.2f}  "
        f"chunks/s {sum(r.chunks for r in rows) / seconds:.2f}"
    )


def _throughput(rows: Sequence[Row], wall_s: float, rss: tuple[str, str]) -> str:
    ok = [r for r in rows if r.state == "succeeded"]
    lines = [
        _UNMASKED_GAP,
        "",
        f"files: {len(rows)}  succeeded: {len(ok)}  wall_s: {wall_s:.1f}",
        _rates("all files", rows),
        _rates("ingested only", ok),
        "(rates divide by the summed per-file ingest_object time)",
        "",
        "stage        p50_ms    p95_ms  (nearest-rank, files that reached the stage)",
    ]
    for stage in STAGES:
        values = [r.stage_ms[stage] for r in rows if stage in r.stage_ms]
        lines.append(f"{stage:<11} {_pct(values, 0.5):>8.1f} {_pct(values, 0.95):>9.1f}")
    sandbox_s = sum(r.stage_ms.get("extract", 0.0) for r in rows if r.sandboxed) / 1000.0
    lines += [
        "",
        f"time in sandboxed extraction: {sandbox_s:.1f} s (a part of the summed ingest time)",
        f"sandbox restarts (Pulse): {METRICS.lens_restart_summary() or 'none'}",
        f"peak RSS MiB: harness={rss[0]} sandbox_children={rss[1]}",
    ]
    if rows:
        warm = [r.ingest_ms for r in rows[1:]]
        warm_mean = statistics.fmean(warm) if warm else rows[0].ingest_ms
        warm_ok = [r.ingest_ms for r in ok[1:]] or [r.ingest_ms for r in ok]
        lines += [
            f"cold (first file processed) ingest_ms: {rows[0].ingest_ms:.1f}   "
            f"warm mean: {warm_mean:.1f}   warm p50: {_pct(warm, 0.5):.1f}",
            "",
            f"Extrapolation, {EXTRAPOLATE_DOCS} documents, at this run's file mix: "
            f"{EXTRAPOLATE_DOCS * warm_mean / 3_600_000.0:.2f} h",
        ]
        if warm_ok:
            lines.append(
                f"  if every file ingested like the successful ones: "
                f"{EXTRAPOLATE_DOCS * statistics.fmean(warm_ok) / 3_600_000.0:.2f} h"
            )
        lines += [
            "Assumptions: one worker, files one after another; the same file mix as this run;",
            "warm per-file mean of ingest_object; fakes for embedding, store and audit, so no",
            "model-server or database time; this machine's load and platform.",
        ]
    return "\n".join(lines) + "\n"


async def run(  # noqa: PLR0913 - a CLI's options map one to one
    source: Path,
    out: Path,
    *,
    raw: bool = False,
    limit: int | None = None,
    only: str = "*",
    env: Mapping[str, str] | None = None,
    repo_root: Path = REPO_ROOT,
) -> list[Row]:
    """Run the harness over ``source`` and write everything under ``out``."""
    if limit is not None and limit < 1:
        msg = "limit must be at least 1"
        raise ValueError(msg)
    out = check_out(out, repo_root)
    files = await asyncio.to_thread(_list_files, source, only, limit)
    _log.info("files found=%d", len(files))
    await asyncio.to_thread(out.mkdir, parents=True, exist_ok=True)
    rows: list[Row] = []
    parsers = worker_parsers(os.environ if env is None else env)
    started = time.perf_counter()
    try:
        try:
            with (out / "summary.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(HEADER)
                for index, path in enumerate(files, start=1):
                    relative = path.relative_to(source).as_posix()
                    rows.append(await _one(parsers, path, relative, index, out, raw=raw))
                    writer.writerow(rows[-1].csv())
                    handle.flush()  # a crash keeps the rows written so far
                    _log.info("file %d/%d state=%s", index, len(files), rows[-1].state)
        finally:
            await asyncio.to_thread(parsers.close)
    finally:
        report = _throughput(rows, time.perf_counter() - started, _peak_rss_mb())
        (out / "throughput.txt").write_text(report, encoding="utf-8")
    _log.info("done files=%d states=%s", len(rows), dict(Counter(r.state for r in rows)))
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dev-only Lens ingestion smoke harness.")
    parser.add_argument("source", type=Path, help="folder of input files (searched recursively)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--raw", action="store_true", help="also write UNMASKED stage dumps")
    parser.add_argument("--limit", type=int, default=None, help="at most N files (N >= 1)")
    parser.add_argument("--only", default="*", help="glob of files to run, e.g. '*.pdf'")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    _log.addHandler(handler)
    _log.setLevel(logging.INFO)
    try:
        rows = asyncio.run(
            run(args.source, args.out, raw=args.raw, limit=args.limit, only=args.only)
        )
    except OutputRefused:
        _log.error("refused: --out is inside the repository; use <repo>/narasimha/ or outside it")
        return 2
    finally:
        _log.removeHandler(handler)
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
