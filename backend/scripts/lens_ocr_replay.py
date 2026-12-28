"""Dev-only: replay saved PaddleOCR-VL page results through the Lens OCR path, with no network.

A model server is slow to start and needs a GPU; its saved replies do not. This reads a folder
of page results (``*_res.json`` from the OCR lab, or the per-page JSON the ``paddleocr-vl-test``
bench writes), and runs each one through exactly what the pipeline runs after a reader
answers: the reply parser, DocIR, the quality gate, and the conversion to pipeline blocks.
With ``--lite DIR`` it also runs the digit cross-check against line-OCR results of the same
pages (matched by file name).

It answers two questions before any server is wired in: does the adapter read every page this
model really produces, and which pages would the gate refuse and why.

Privacy (I-1, I-6): the pages are real documents. This prints counts, labels and reason codes
only. Nothing is written unless ``--out`` is given, and ``--out`` writes DocIR, which holds the
pages' unmasked text: it may not point into the repository except under ``<repo>/narasimha/``
(git-ignored). Never commit or share it.

Usage (from ``backend/``)::

    uv run python scripts/lens_ocr_replay.py <folder> [--lite DIR] [--hints hi,en] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from utinix.lens.api import (
    DocIR,
    DocKind,
    DocPage,
    ExtractorRun,
    OcrPage,
    OcrReplyError,
    PageRoute,
    blocks_from_docir,
    cross_check_tables,
    docir_blocks,
    docir_to_wire,
    judge_page,
    parse_paddleocr_lines,
    parse_paddleocr_vl,
)

REPO = Path(__file__).resolve().parents[2]
PRIVATE = REPO / "narasimha"
_PLACEHOLDER_SHA = "0" * 64  # a replay has no source file to hash


def _say(line: str = "") -> None:
    sys.stdout.write(line + "\n")


def _page_number(raw: object, fallback: int) -> int:
    if isinstance(raw, dict):
        index = cast("dict[str, object]", raw).get("page_index")
        if isinstance(index, int) and not isinstance(index, bool) and index >= 0:
            return index + 1
    return fallback


def _load(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _check_out(out: Path | None) -> None:
    if out is None:
        return
    resolved = out.resolve()
    if resolved.is_relative_to(REPO) and not resolved.is_relative_to(PRIVATE):
        raise SystemExit("--out holds unmasked text: it may not be inside the repository")
    resolved.mkdir(parents=True, exist_ok=True)


def _lite_page(lite_dir: Path | None, name: str, page: OcrPage) -> OcrPage | None:
    if lite_dir is None:
        return None
    path = lite_dir / name
    if not path.is_file():
        return None
    try:
        return parse_paddleocr_lines(
            _load(path), page=page.page, width=page.width, height=page.height
        )
    except (OcrReplyError, ValueError):
        return None


def replay(folder: Path, lite_dir: Path | None, hints: Sequence[str], out: Path | None) -> int:
    """Replay every JSON under `folder`; returns the number of pages that would be refused."""
    files = sorted(folder.rglob("*.json"))
    kinds: Counter[str] = Counter()
    verdicts: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    for position, path in enumerate(files, start=1):
        try:
            raw = _load(path)
            page = parse_paddleocr_vl(raw, page=_page_number(raw, position))
        except (OcrReplyError, ValueError):
            totals["not_a_page_result"] += 1  # a summary file, or a shape this adapter refuses
            continue
        blocks = docir_blocks(page, PageRoute.OCR_VLM)
        verdict = judge_page(blocks, language_hints=hints)
        kinds.update(block.kind.value for block in blocks)
        verdicts[verdict.reason or "ok"] += 1
        totals["pages"] += 1
        tables = [block for block in blocks if block.kind is DocKind.TABLE]
        totals["tables"] += len(tables)
        totals["tables_with_grid"] += sum(1 for block in tables if block.table is not None)
        kept, dropped = blocks_from_docir(blocks, flat=True)
        totals["pipeline_blocks"] += len(kept)
        totals["running_lines_dropped"] += dropped
        lite = _lite_page(lite_dir, path.name, page)
        if lite is not None:
            for check in cross_check_tables(blocks, lite):
                totals["tables_cross_checked"] += check.checked
                totals["tables_digit_mismatch"] += check.mismatch
        if out is not None:
            document = DocIR(
                doc_id=f"replay-{position}",
                sha256=_PLACEHOLDER_SHA,
                mime="application/pdf",
                page_count=page.page,
                language_hints=tuple(hints),
                extractor_runs=(ExtractorRun(page.engine, "", PageRoute.OCR_VLM, (page.page,)),),
                pages=(
                    DocPage(page.page, page.width, page.height, PageRoute.OCR_VLM, verdict.score),
                ),
                blocks=blocks,
            )
            target = out / f"{position:05d}.docir.json"
            target.write_text(json.dumps(docir_to_wire(document), ensure_ascii=False), "utf-8")

    _say(f"files read: {len(files)}")
    for name in sorted(totals):
        _say(f"  {name}: {totals[name]}")
    _say("block kinds: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
    _say("quality gate: " + ", ".join(f"{k}={v}" for k, v in sorted(verdicts.items())))
    return sum(count for reason, count in verdicts.items() if reason not in ("ok", "empty"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay saved PaddleOCR-VL page results through the Lens OCR path."
    )
    parser.add_argument("folder", type=Path, help="folder of saved page results (searched deeply)")
    parser.add_argument("--lite", type=Path, default=None, help="line-OCR results, same names")
    parser.add_argument("--hints", default="", help="expected languages, e.g. hi,en")
    parser.add_argument("--out", type=Path, default=None, help="write DocIR here (UNMASKED text)")
    args = parser.parse_args(argv)
    folder = cast("Path", args.folder)
    if not folder.is_dir():
        raise SystemExit("the folder does not exist")
    out = cast("Path | None", args.out)
    _check_out(out)
    hints = [hint for hint in cast("str", args.hints).split(",") if hint]
    refused = replay(folder, cast("Path | None", args.lite), hints, out)
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
