"""The optional stage observer: every stage reports, in order, and the default costs nothing."""

from __future__ import annotations

import asyncio

from utinix.lens.api import IngestionDeps, ParsedDocument, default_registry, ingest_object
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.lens.ports import IngestionJob, JobState

BODY = ("The tariff schedule applies to every consumer in the licensed area. " * 12).encode()


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, float, object]] = []

    def on_stage(self, name: str, seconds: float, artefact: object) -> None:
        self.calls.append((name, seconds, artefact))


def _run(observer: _Recorder | None) -> IngestionJob:
    deps = IngestionDeps(
        objects=FakeObjectStore({"o": BODY}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
        observer=observer,
    )
    job = IngestionJob(job_id="j", collection_id="c", object_ref="o", filename="a.txt")
    return asyncio.run(ingest_object(deps, job))


def test_every_stage_reports_in_pipeline_order() -> None:
    recorder = _Recorder()
    assert _run(recorder).state is JobState.SUCCEEDED
    names = [name for name, _, _ in recorder.calls]
    assert names == [
        "detect",
        "extract",
        "quality",
        "normalize",
        "injection",
        "mask",
        "chunk",
        "embed",
        "store",
    ]
    assert all(seconds >= 0.0 for _, seconds, _ in recorder.calls)
    extract = {name: art for name, _, art in recorder.calls}["extract"]
    assert isinstance(extract, tuple)
    assert isinstance(extract[0], ParsedDocument)
    assert isinstance(extract[1], str)
    assert extract[1]


def test_no_observer_by_default() -> None:
    assert _run(None).state is JobState.SUCCEEDED
