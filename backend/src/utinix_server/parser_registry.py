"""The Lens worker's parsers, best first, and which of them run in a sandboxed child.

Docling joins only behind its flag (register: ``docs/flags.md``), which stays off until a
budget-sheet entry exists for its memory. Building the registry starts no process: a sandbox
starts its child on its first parse.

Environment:
    UTINIX_LENS_DOCLING       ``on`` or ``off`` (default); any other value stops start-up
    UTINIX_DOCLING_ARTIFACTS  Docling's model weights folder; required when the flag is on

Owner: Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from utinix.lens.api import (
    DOCLING_MEDIA_TYPES,
    ExtractorPort,
    ExtractorRegistry,
    TabularExtractor,
    TextExtractor,
)
from utinix_server.parser_sandbox import SandboxedExtractor, SandboxLimits

DOCLING_FLAG: Final = "UTINIX_LENS_DOCLING"
DOCLING_ARTIFACTS: Final = "UTINIX_DOCLING_ARTIFACTS"
DOCLING_FACTORY: Final = "utinix.lens.api:docling_extractor"
# (name, factory path, media types): sandboxed parsers tried after Docling. pypdf and DOCX
# join here once #295 and #296 merge (Task 15).
SANDBOXED_FALLBACKS: tuple[tuple[str, str, frozenset[str]], ...] = ()
# Light parsers that run in the worker itself. JSON joins once #296 merges.
IN_PROCESS: tuple[Callable[[], ExtractorPort], ...] = (TextExtractor, TabularExtractor)
_LIMITS: Final = SandboxLimits()


def docling_enabled(env: Mapping[str, str]) -> bool:
    """Whether Docling is on. Unset means off; a typo stops the worker instead of guessing."""
    value = env.get(DOCLING_FLAG, "off")
    if value not in {"on", "off"}:
        raise ValueError(f"{DOCLING_FLAG} must be 'on' or 'off'")
    return value == "on"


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
    """Docling (sandboxed, if on), then the sandboxed fallbacks, then the in-process parsers."""
    sandboxes: list[SandboxedExtractor] = []
    if docling_enabled(env):
        artifacts = env.get(DOCLING_ARTIFACTS, "")
        if not artifacts:
            raise ValueError(f"{DOCLING_FLAG}=on needs {DOCLING_ARTIFACTS}")
        sandboxes.append(
            SandboxedExtractor(
                DOCLING_FACTORY,
                DOCLING_MEDIA_TYPES,
                name="docling",
                limits=limits,
                factory_kwargs={"artifacts_path": artifacts},
                environ=env,
            )
        )
    sandboxes.extend(
        SandboxedExtractor(factory, media_types, name=name, limits=limits, environ=env)
        for name, factory, media_types in SANDBOXED_FALLBACKS
    )
    in_process = tuple(make() for make in IN_PROCESS)
    return WorkerParsers(ExtractorRegistry((*sandboxes, *in_process)), tuple(sandboxes), limits)
