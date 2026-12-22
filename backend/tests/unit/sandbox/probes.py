"""Test-only probe extractor for the parser sandbox tests. Never import it from shipped code.

It runs inside the sandbox's child process. Each payload picks one behaviour (a result, a typed
failure, a plain error, a hang, a crash, an invalid result, stdout noise) that the parent must
turn into a typed outcome.
"""

from __future__ import annotations

import os
from dataclasses import replace

from utinix.lens.api import (
    Block,
    BlockKind,
    DocumentMeta,
    FailureReason,
    IngestionError,
    ParsedDocument,
)

_PLANTED = "UTINIX_WORKER_DATABASE_URL"


class ProbeExtractor:
    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({"text/plain"})

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        page: int | None = None
        match payload:
            case b"typed":
                raise IngestionError(FailureReason.ENCRYPTED, "pdf_encrypted")
            case b"plain":
                msg = "probe plain error"
                raise RuntimeError(msg)
            case b"block":
                read_end, _write_end = os.pipe()
                text = os.read(read_end, 1).decode()  # nothing ever writes: blocks forever
            case b"crash":
                os._exit(3)
            case b"invalid":
                text, page = "x", -1  # Block does not validate; the parent's decoder must
            case b"noisy":
                print("warning", flush=True)  # noqa: T201 - the noise is what this probe tests
                text = "noisy"
            case b"env":
                seen = "present" if _PLANTED in os.environ else "absent"
                text = f"{seen} {os.environ.get('HF_HUB_OFFLINE', '')}"
            case b"pid":
                text = str(os.getpid())
            case _:
                text = payload.removeprefix(b"echo:").decode()
        block = Block(BlockKind.PARAGRAPH, text, page=page)
        return ParsedDocument(meta=replace(meta, title="child title"), blocks=(block,))


def probe_extractor() -> ProbeExtractor:
    return ProbeExtractor()
