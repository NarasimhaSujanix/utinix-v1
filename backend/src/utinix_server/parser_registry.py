"""The Lens worker's parsers, best first, and which of them run in a sandboxed child.

Docling joins only behind its flag (register: ``docs/flags.md``), which stays off until a
budget-sheet entry exists for its memory. Building the registry starts no process: a sandbox
starts its child on its first parse.

OCR joins only behind its own flag, off for the same reason. With it on, the worker sends the
pages that have no usable text to the OCR service, after drawing them in a sandboxed child.
A second sandboxed child takes the pictures embedded in PPTX and DOCX files out of the package.

Environment:
    UTINIX_LENS_DOCLING       ``on`` or ``off`` (default); any other value stops start-up
    UTINIX_DOCLING_ARTIFACTS  Docling's model weights folder; required when the flag is on
    UTINIX_LENS_OCR           ``on`` or ``off`` (default); any other value stops start-up
    UTINIX_OCR_URL            the OCR service (``deploy/lens``); required when that flag is on
    UTINIX_OCR_CONCURRENCY    pages read at once by one job, 1 to 16 (default 2)
    UTINIX_OCR_LANGUAGES      the languages the documents are in, e.g. ``hi,en`` (default none:
                              the check that a page came back in an expected script is off)

Owner: Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from utinix.lens.api import ROUTED_PARSERS, ExtractorPort, ExtractorRegistry, OcrDeps, OcrPort
from utinix_server.parser_child import MAX_FRAME
from utinix_server.parser_sandbox import (
    SandboxedExtractor,
    SandboxedPageRenderer,
    SandboxedPictureReader,
    SandboxLimits,
)

DOCLING_FLAG: Final = "UTINIX_LENS_DOCLING"
DOCLING_ARTIFACTS: Final = "UTINIX_DOCLING_ARTIFACTS"
# The file-size policy belongs to the Lens profiles (Chat 25 MiB at the intake gate; Knowledge
# has no limit for now), so the sandbox does not add a smaller one of its own: its payload cap
# is what one frame of the child protocol can carry. What still bounds a parse is the child's
# memory cap and its deadline, both typed refusals.
_LIMITS: Final = SandboxLimits(payload_bytes=MAX_FRAME)
OCR_FLAG: Final = "UTINIX_LENS_OCR"
OCR_URL: Final = "UTINIX_OCR_URL"
OCR_CONCURRENCY: Final = "UTINIX_OCR_CONCURRENCY"
OCR_LANGUAGES: Final = "UTINIX_OCR_LANGUAGES"
RENDERER: Final = "utinix.lens.api:pdf_page_renderer"
# A picture is at most 16 megapixels of one byte, so a frame larger than that (plus what zlib
# and the PNG chunks add) is not one. A batch is a few pages: a minute is a page gone wrong.
_RENDER_LIMITS: Final = SandboxLimits(
    base_seconds=60.0, cap_seconds=120.0, payload_bytes=MAX_FRAME, reply_bytes=17 * 1024**2
)
PICTURE_READER: Final = "utinix.lens.api:office_picture_reader"
# An embedded picture is sent as it is in the package, at most 16 MiB (the reader's own cap), so
# a larger frame is not one. A call is at most 16 pictures copied out of a zip: a minute is ample.
_PICTURE_LIMITS: Final = SandboxLimits(
    base_seconds=60.0, cap_seconds=120.0, payload_bytes=MAX_FRAME, reply_bytes=17 * 1024**2
)


def _switch(env: Mapping[str, str], flag: str) -> bool:
    """A flag's value. Unset means off; a typo stops the worker instead of guessing."""
    value = env.get(flag, "off")
    if value not in {"on", "off"}:
        raise ValueError(f"{flag} must be 'on' or 'off'")
    return value == "on"


def docling_enabled(env: Mapping[str, str]) -> bool:
    """Whether Docling is on."""
    return _switch(env, DOCLING_FLAG)


def ocr_service_url(env: Mapping[str, str]) -> str | None:
    """The OCR service's address, or None when OCR is off."""
    if not _switch(env, OCR_FLAG):
        return None
    url = env.get(OCR_URL, "")
    if not url:
        raise ValueError(f"{OCR_FLAG}=on needs {OCR_URL}")
    return url


@dataclass(frozen=True, slots=True)
class WorkerOcr:
    """What the pipeline needs to read scans, and the sandbox in it that holds a child."""

    deps: OcrDeps
    renderer: SandboxedPageRenderer
    picture_reader: SandboxedPictureReader
    """Reads the pictures embedded in PPTX and DOCX files (a `PictureReadPort`)."""

    def close(self) -> None:
        """Stop both children. Blocks while a batch is being drawn or read, at most two minutes
        each."""
        with contextlib.ExitStack() as stack:  # the second closes even if the first raises
            stack.callback(self.picture_reader.close)
            stack.callback(self.renderer.close)


def worker_ocr(env: Mapping[str, str], ocr: OcrPort) -> WorkerOcr:
    """`ocr` with a sandboxed page renderer and the deployment's settings."""
    renderer = SandboxedPageRenderer(RENDERER, limits=_RENDER_LIMITS, environ=env)
    picture_reader = SandboxedPictureReader(PICTURE_READER, limits=_PICTURE_LIMITS, environ=env)
    try:
        concurrency = int(env.get(OCR_CONCURRENCY, "2"))
    except ValueError:
        raise ValueError(f"{OCR_CONCURRENCY} must be a whole number") from None
    languages = tuple(
        code for part in env.get(OCR_LANGUAGES, "").split(",") if (code := part.strip().lower())
    )
    deps = OcrDeps(
        ocr=ocr,
        renderer=renderer,
        concurrency=concurrency,
        language_hints=languages,
        pictures=picture_reader,
    )
    return WorkerOcr(deps, renderer, picture_reader)


@dataclass(frozen=True, slots=True)
class WorkerParsers:
    """The worker's registry, and the sandboxes in it that hold child processes."""

    registry: ExtractorRegistry
    sandboxes: tuple[SandboxedExtractor, ...]
    limits: SandboxLimits = _LIMITS

    def close(self) -> None:
        """Stop every child. It blocks: each slot busy with a parse is waited for, up to the
        sandbox's ``cap_seconds`` and then a 5 s grace, so call it off the event loop and give
        the service manager's stop timeout room for it."""
        with contextlib.ExitStack() as stack:  # every sandbox closes even if one raises
            for sandbox in self.sandboxes:
                stack.callback(sandbox.close)


def worker_parsers(env: Mapping[str, str], *, limits: SandboxLimits = _LIMITS) -> WorkerParsers:
    """The Lens parser table in its order, with Docling at its slot only when the flag is on."""
    docling = docling_enabled(env)
    artifacts = env.get(DOCLING_ARTIFACTS, "")
    if docling and not artifacts:
        raise ValueError(f"{DOCLING_FLAG}=on needs {DOCLING_ARTIFACTS}")
    sandboxes: list[SandboxedExtractor] = []
    ordered: list[ExtractorPort] = []
    for slot in ROUTED_PARSERS:
        if slot.name == "docling" and not docling:
            continue
        if not slot.sandboxed:
            ordered.append(slot.build())
            continue
        kwargs = {"artifacts_path": artifacts} if slot.name == "docling" else None
        sandbox = SandboxedExtractor(
            slot.factory,
            slot.media_types,
            name=slot.name,
            limits=limits,
            factory_kwargs=kwargs,
            environ=env,
        )
        sandboxes.append(sandbox)
        ordered.append(sandbox)
    return WorkerParsers(ExtractorRegistry(ordered), tuple(sandboxes), limits)
