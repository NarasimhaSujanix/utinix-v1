"""All document versions of the corpus, generated and hand-written, checked as one set."""

from __future__ import annotations

from collections import defaultdict

from utinix_synth.corpus.model import Document, load_markdown_documents
from utinix_synth.corpus.templates import generated_documents
from utinix_synth.world import World


def build_documents(world: World) -> list[Document]:
    """Every version, ordered by document key then version. Raises on an inconsistent set.

    ``world`` is the source of ids and dates; the documents themselves depend only on the
    world's fixed modules, so every world gives the same text.
    """
    del world
    docs = sorted(
        [*generated_documents(), *load_markdown_documents()], key=lambda d: (d.key, d.version)
    )
    lineages: dict[str, list[Document]] = defaultdict(list)
    for doc in docs:
        lineages[doc.key].append(doc)
    for key, versions in lineages.items():
        if [d.version for d in versions] != list(range(1, len(versions) + 1)):
            raise ValueError(f"{key}: versions must run 1, 2, ... without gaps")
        dates = [d.effective_from for d in versions]
        if dates != sorted(dates) or len(set(dates)) != len(dates):
            raise ValueError(f"{key}: later versions must take effect later")
        if len({d.collection for d in versions}) != 1:
            raise ValueError(f"{key}: all versions must be in one collection")
    titles = [d.title for d in docs if d.version == len(lineages[d.key])]
    if len(set(titles)) != len(titles):
        raise ValueError("two current documents share a title")
    return docs


def lineages(docs: list[Document]) -> dict[str, list[Document]]:
    out: dict[str, list[Document]] = defaultdict(list)
    for doc in docs:
        out[doc.key].append(doc)
    return dict(out)


def current(docs: list[Document]) -> list[Document]:
    """The latest version of each document."""
    return [versions[-1] for versions in lineages(docs).values()]
