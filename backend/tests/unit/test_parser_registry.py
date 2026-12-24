"""The worker's parser registry: Docling behind `UTINIX_LENS_DOCLING`, sandboxed, built lazily."""

from __future__ import annotations

import asyncio
import subprocess
import threading
import uuid
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest

from utinix.api.lens_adapters import build_worker_deps
from utinix.cortex.fakes import FakeEmbedder
from utinix.lens.api import ExtractorRegistry
from utinix.lens.fakes import FakeOcr
from utinix.lens.ports import NamedExtractor
from utinix.vault.fakes import (
    FakeChunkRepository,
    FakeIngestionQueue,
    FakeKnowledgeIntake,
    FakeObjectStore,
    FakeRetrieval,
)
from utinix_server import lens_worker, parser_sandbox
from utinix_server.parser_registry import (
    DOCLING_FLAG,
    OCR_FLAG,
    WorkerParsers,
    docling_enabled,
    ocr_service_url,
    worker_ocr,
    worker_parsers,
)
from utinix_server.parser_sandbox import SandboxLimits

PDF = "application/pdf"
ORG = uuid.uuid4()
ON = {DOCLING_FLAG: "on", "UTINIX_DOCLING_ARTIFACTS": "/weights"}


def _first_name(parsers: WorkerParsers, media_type: str) -> str:
    first = parsers.registry.resolve(media_type)[0]
    assert isinstance(first, NamedExtractor)
    return first.parser_name


def _name(extractor: object) -> str:
    assert isinstance(extractor, NamedExtractor)
    return extractor.parser_name


def test_flag_off_by_default() -> None:
    assert docling_enabled({}) is False
    assert docling_enabled({DOCLING_FLAG: "off"}) is False
    parsers = worker_parsers({})
    assert [_name(e) for e in parsers.registry.resolve(PDF)] == ["pdfium", "pypdf"]
    assert len(parsers.sandboxes) == 5  # every sandboxed slot but Docling


def test_flag_on_puts_docling_first_except_for_docx() -> None:
    parsers = worker_parsers(ON)
    assert docling_enabled(ON) is True
    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    pptx = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    for media_type in (PDF, pptx):
        assert _first_name(parsers, media_type) == "docling"
    assert [_name(e) for e in parsers.registry.resolve(docx)] == ["docx", "docling"]
    assert [_name(e) for e in parsers.registry.resolve(PDF)] == ["docling", "pdfium", "pypdf"]
    assert len(parsers.sandboxes) == 6


def test_flag_on_without_artifacts_refuses() -> None:
    with pytest.raises(ValueError, match="UTINIX_DOCLING_ARTIFACTS"):
        worker_parsers({DOCLING_FLAG: "on"})


@pytest.mark.parametrize("value", ["yes", "ON", "", "1"])
def test_bad_flag_value_refuses(value: str) -> None:
    with pytest.raises(ValueError, match=DOCLING_FLAG):
        docling_enabled({DOCLING_FLAG: value})


@pytest.mark.parametrize("env", [{}, ON])
def test_text_and_tabular_always_present(env: dict[str, str]) -> None:
    registry = worker_parsers(env).registry
    assert registry.resolve("text/plain")
    assert registry.resolve("text/markdown")
    assert registry.resolve("text/csv")


def test_no_child_started_by_building_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[object] = []

    def record(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        started.append(args)
        raise AssertionError

    monkeypatch.setattr(parser_sandbox.subprocess, "Popen", record)
    parsers = worker_parsers(ON)
    parsers.close()  # closing a sandbox that never parsed starts nothing either
    assert started == []


def test_build_worker_deps_uses_given_registry(tmp_path: Path) -> None:
    chunks = FakeChunkRepository(FakeRetrieval())
    registry = ExtractorRegistry(())
    deps = build_worker_deps(
        org_id=ORG,
        worker="w1",
        queue=FakeIngestionQueue(),
        intake=FakeKnowledgeIntake(chunks, ORG, collections={}),
        chunks=chunks,
        objects=FakeObjectStore(),
        embedder=FakeEmbedder(dim=1024),
        manifest=tmp_path / "sources.json",
        registry=registry,
    )
    assert deps.registry is registry


# The worker's wiring. `lens_worker.run` cannot start on Windows (signal handlers), so these
# fake every service it builds and check only how it uses the parsers.
WORKER_ENV = {"UTINIX_WORKER_DATABASE_URL": "postgresql://unused", "UTINIX_DEV_ORG_ID": str(ORG)}


class _Parsers:
    def __init__(self, limits: SandboxLimits | None = None) -> None:
        self.registry = ExtractorRegistry(())
        self.limits = limits or SandboxLimits()
        self.closed_on: list[threading.Thread] = []

    def close(self) -> None:
        self.closed_on.append(threading.current_thread())


def _fake_services(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    vault = MagicMock(**{"create_engine.return_value": AsyncMock()})
    monkeypatch.setattr(lens_worker, "vault", vault)
    monkeypatch.setattr(lens_worker, "load_catalogue", MagicMock())
    monkeypatch.setattr(lens_worker, "VLLMCortex", MagicMock(return_value=AsyncMock()))
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "add_signal_handler", MagicMock())
    return vault


async def test_worker_passes_the_registry_and_closes_parsers_off_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_services(monkeypatch)
    parsers = _Parsers()
    build = MagicMock(return_value=MagicMock(job_deadline_seconds=900.0))
    monkeypatch.setattr(lens_worker, "worker_parsers", MagicMock(return_value=parsers))
    monkeypatch.setattr(lens_worker, "build_worker_deps", build)
    monkeypatch.setattr(lens_worker, "work", AsyncMock(side_effect=RuntimeError("stop")))
    with pytest.raises(RuntimeError):
        await lens_worker.run(WORKER_ENV)
    assert build.call_args.kwargs["registry"] is parsers.registry
    (closer,) = parsers.closed_on  # closed even though the work loop failed
    assert closer is not threading.current_thread()  # a busy slot must not block the loop


async def test_bad_flag_stops_the_worker_before_any_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = _fake_services(monkeypatch)
    with pytest.raises(ValueError, match=DOCLING_FLAG):
        await lens_worker.run({**WORKER_ENV, DOCLING_FLAG: "yes"})
    cast("MagicMock", vault.create_engine).assert_not_called()


def _worker_job_deadline(tmp_path: Path) -> float:
    chunks = FakeChunkRepository(FakeRetrieval())
    return build_worker_deps(
        org_id=ORG,
        worker="w1",
        queue=FakeIngestionQueue(),
        intake=FakeKnowledgeIntake(chunks, ORG, collections={}),
        chunks=chunks,
        objects=FakeObjectStore(),
        embedder=FakeEmbedder(dim=1024),
        manifest=tmp_path / "sources.json",
    ).job_deadline_seconds


def test_the_default_parse_worst_case_ends_inside_the_job_deadline(tmp_path: Path) -> None:
    limits = worker_parsers(ON).limits
    job_deadline = _worker_job_deadline(tmp_path)
    assert limits.worst_case_seconds + lens_worker.STAGE_MARGIN_SECONDS < job_deadline
    lens_worker.check_job_deadline(limits, job_deadline)  # does not raise


def test_the_default_longest_chain_fits_the_job_deadline() -> None:
    chain = len(worker_parsers(ON).registry.resolve(PDF))
    assert chain == 3  # docling, pdfium, pypdf
    lens_worker.check_job_deadline(SandboxLimits(), 900.0, chain)  # does not raise


def test_a_cap_that_fits_one_parse_but_not_the_chain_is_refused() -> None:
    limits = SandboxLimits(cap_seconds=800.0)  # 30 + 800 + 5 + 60 = 895 < 900 for one parse
    lens_worker.check_job_deadline(limits, 900.0)  # does not raise
    with pytest.raises(ValueError, match="job deadline"):
        lens_worker.check_job_deadline(limits, 900.0, chain_length=3)  # +20 s of quick failures


@pytest.mark.parametrize(
    "limits",
    [
        SandboxLimits(cap_seconds=900.0),  # the old cap: 30 + 900 + 5 outlasts a 900 s job
        SandboxLimits(cap_seconds=805.0),  # 30 + 805 + 5 + 60 margin is exactly 900: too tight
        SandboxLimits(init_seconds=120.0),
    ],
)
def test_limits_a_parse_could_outlast_the_job_with_are_refused(limits: SandboxLimits) -> None:
    with pytest.raises(ValueError, match="job deadline"):
        lens_worker.check_job_deadline(limits, 900.0)


async def test_the_worker_refuses_to_start_when_a_parse_can_outlast_the_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_services(monkeypatch)
    parsers = _Parsers(SandboxLimits(cap_seconds=900.0))
    work = AsyncMock()
    monkeypatch.setattr(lens_worker, "worker_parsers", MagicMock(return_value=parsers))
    monkeypatch.setattr(
        lens_worker,
        "build_worker_deps",
        MagicMock(return_value=MagicMock(job_deadline_seconds=900.0)),
    )
    monkeypatch.setattr(lens_worker, "work", work)
    with pytest.raises(ValueError, match="job deadline"):
        await lens_worker.run(WORKER_ENV)
    work.assert_not_called()
    assert parsers.closed_on  # what was built is still closed


def test_ocr_is_off_by_default_and_needs_an_address() -> None:
    assert ocr_service_url({}) is None
    assert ocr_service_url({OCR_FLAG: "off", "UTINIX_OCR_URL": "http://ocr:8119"}) is None
    assert ocr_service_url({OCR_FLAG: "on", "UTINIX_OCR_URL": "http://ocr:8119"}) == (
        "http://ocr:8119"
    )
    with pytest.raises(ValueError, match="UTINIX_OCR_URL"):
        ocr_service_url({OCR_FLAG: "on"})
    with pytest.raises(ValueError, match=OCR_FLAG):
        ocr_service_url({OCR_FLAG: "true"})


def test_ocr_settings_come_from_the_environment() -> None:
    plain = worker_ocr({}, FakeOcr()).deps
    assert (plain.concurrency, plain.language_hints) == (2, ())
    env = {"UTINIX_OCR_CONCURRENCY": "4", "UTINIX_OCR_LANGUAGES": " HI, en ,"}
    tuned = worker_ocr(env, FakeOcr()).deps
    assert (tuned.concurrency, tuned.language_hints) == (4, ("hi", "en"))


@pytest.mark.parametrize(
    "env",
    [
        {"UTINIX_OCR_CONCURRENCY": "two"},
        {"UTINIX_OCR_CONCURRENCY": "0"},
        {"UTINIX_OCR_CONCURRENCY": "17"},
        {"UTINIX_OCR_LANGUAGES": "hindi"},
    ],
)
def test_a_bad_ocr_setting_stops_start_up(env: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"CONCURRENCY|ocr deps"):
        worker_ocr(env, FakeOcr())
