"""Golden retrieval cases over the synthetic corpus: load them, check them, score a result list.

Pure functions, no database and no model. ``scripts/retrieval_recall.py`` runs the real thing.

A case (``evals/golden/<family>/retrieval.jsonl``, schema ``evals/schema/golden-case.schema.json``)
names its gold clauses as ``<document>@<version>#<clause>``. Lens cuts a document its own way, so a
clause is not matched by key but by evidence: ``answer_points`` are exact phrases of the gold
clauses. A passage counts for a clause when it comes from the same document version, names the
clause's heading (in its text or breadcrumb) and holds one of the phrases; the clause is found once
every phrase has been seen. The phrases may be in different passages, because one parser cuts a
clause per sub-clause and another keeps it whole. A phrase the parser garbled is never found.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

from utinix_synth.corpus.chunker import chunk_document
from utinix_synth.corpus.model import Document

_SPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    stratum: str
    lang: str
    question: str
    groups: frozenset[str]
    as_of: date
    points: tuple[str, ...]
    gold: tuple[str, ...]
    forbidden: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Passage:
    """One retrieved or indexed passage: the document version it is from, and its text."""

    ref: str  # "<document>@<version>"
    text: str
    breadcrumb: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Clause:
    heading: str  # its own heading, normalised; empty for the text before the first one
    text: str


def normalise(text: str) -> str:
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", text)).strip().casefold()


def load_cases(root: Path) -> list[Case]:
    return [
        _case(cast("dict[str, object]", json.loads(line)))
        for path in sorted(root.glob("*/retrieval.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _case(row: Mapping[str, object]) -> Case:
    expected = cast("Mapping[str, list[str]]", row["expected"])
    return Case(
        id=str(row["id"]),
        stratum=str(row["stratum"]),
        lang=str(row["lang"]),
        question=str(row["question"]),
        groups=frozenset(cast("list[str]", row["asker_groups"])),
        as_of=date.fromisoformat(str(row["as_of"])),
        points=tuple(expected.get("answer_points", ())),
        gold=tuple(expected.get("gold_clauses", ())),
        forbidden=tuple(expected.get("must_not_cite", ())),
    )


def corpus_clauses(docs: Sequence[Document]) -> dict[str, Clause]:
    """``<document>@<version>#<clause>`` -> the clause, over every document version."""
    clauses: dict[str, Clause] = {}
    for doc in docs:
        for chunk in chunk_document(doc):
            ref = f"{doc.ref}#{chunk.clause_key}"
            before = clauses[ref].text if ref in clauses else ""
            heading = normalise(chunk.heading.rpartition(" > ")[2])
            clauses[ref] = Clause(heading, f"{before} {normalise(chunk.content)}".strip())
    return clauses


def evidence(case: Case, clauses: Mapping[str, Clause]) -> dict[str, tuple[str, ...]]:
    """Gold clause -> the case's phrases that are in it, normalised."""
    points = [normalise(p) for p in case.points]
    return {ref: tuple(p for p in points if p in clauses[ref].text) for ref in case.gold}


def problems(case: Case, docs: Sequence[Document], clauses: Mapping[str, Clause]) -> list[str]:
    """Why a case cannot be scored; empty when it is sound."""
    found: list[str] = []
    by_ref = {doc.ref: doc for doc in docs}
    unknown = [ref for ref in (*case.gold, *case.forbidden) if ref not in clauses]
    if unknown:
        return [f"no such clause: {ref}" for ref in unknown]
    proof = evidence(case, clauses)
    found += [f"no answer point is in {ref}" for ref, points in proof.items() if not points]
    held = {p for points in proof.values() for p in points}
    found += [f"not in a gold clause: {p!r}" for p in case.points if normalise(p) not in held]
    for ref in case.gold:
        doc = by_ref[ref.partition("#")[0]]
        if not case.groups & set(doc.audience):
            found.append(f"the asker may not read {ref}")
        if doc is not in_force(doc.key, case.as_of, docs):
            found.append(f"{ref} is not in force on {case.as_of}")
    if case.stratum == "not_permitted":
        found += [
            f"the asker may read {ref}"
            for ref in case.forbidden
            if case.groups & set(by_ref[ref.partition("#")[0]].audience)
        ]
    elif not case.gold:
        found.append("no gold clause")
    return found


def in_force(key: str, day: date, docs: Sequence[Document]) -> Document | None:
    started = [d for d in docs if d.key == key and d.effective_from <= day]
    return max(started, key=lambda d: d.effective_from, default=None)


def rank_of(
    ref: str, clause: Clause, points: Sequence[str], passages: Sequence[Passage]
) -> int | None:
    """1-based position by which every phrase of the clause has been seen; None if one never is."""
    if not points:
        raise ValueError(f"{ref}: a clause needs evidence to be found")
    document = ref.partition("#")[0]
    waiting = set(points)
    for position, passage in enumerate(passages, start=1):
        if passage.ref != document:
            continue
        text = normalise(passage.text)
        if clause.heading in normalise(" ".join(passage.breadcrumb)) or clause.heading in text:
            waiting -= {point for point in waiting if point in text}
            if not waiting:
                return position
    return None


def recall(ranks: Sequence[int | None], k: int) -> float:
    """Share of a case's gold clauses found in the first ``k`` passages."""
    if not ranks:
        raise ValueError("recall needs at least one gold clause")
    return sum(rank is not None and rank <= k for rank in ranks) / len(ranks)


def leaked(case: Case, passages: Sequence[Passage]) -> list[str]:
    """Documents that must not come back for this asker and date, but did."""
    barred = {ref.partition("#")[0] for ref in case.forbidden}
    return sorted(barred & {p.ref for p in passages})
