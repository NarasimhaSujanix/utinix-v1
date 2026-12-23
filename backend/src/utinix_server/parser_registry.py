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
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from utinix.lens.api import ROUTED_PARSERS, ExtractorPort, ExtractorRegistry
from utinix_server.parser_sandbox import SandboxedExtractor, SandboxLimits

DOCLING_FLAG: Final = "UTINIX_LENS_DOCLING"
DOCLING_ARTIFACTS: Final = "UTINIX_DOCLING_ARTIFACTS"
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
