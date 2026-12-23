"""PDF text extraction for chat-attached documents (ADR 0023).

Behaviour that is load-bearing beyond "run pypdf and return the text":

- Encrypted PDFs raise ``ENCRYPTED``, never attempt a blank-password unlock. An encrypted
  file the uploader cannot decrypt is quarantined as visible; silently succeeding against a
  decoy copy would hide the mismatch.
- A PDF that parses cleanly but yields no extractable text (scan-only, no text layer) raises
  ``EMPTY_DOCUMENT`` with code ``no_text_layer``. The user needs to know the file reached us
  and could not be read, rather than see later answers with no citations into it.
- Each page becomes one ``Block`` with its ``page`` set. The chunker owns how pages are
  split into chunks; keeping one page per block means a retrieval can tell the user which
  page the quote came from without re-reading the source.
- Nothing from the file's own metadata reaches ``DocumentMeta.title``: a PDF /Title field
  routinely carries the author's name or a path (I-1). The title is left to the caller,
  which uses the chat-attached filename after Shield has masked it.
"""

from __future__ import annotations

from io import BytesIO

import pypdf
from pypdf.errors import DependencyError, PdfReadError, PyPdfError

from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import Block, BlockKind, DocumentMeta, ParsedDocument

_CLAIMED = frozenset({"application/pdf"})


class PdfExtractor:
    """Handles ``application/pdf`` via pypdf's text layer. No OCR; OCR is Stage 2."""

    @property
    def media_types(self) -> frozenset[str]:
        return _CLAIMED

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        try:
            reader = pypdf.PdfReader(BytesIO(payload), strict=False)
        except PdfReadError as error:
            raise IngestionError(FailureReason.CORRUPT, "pdf_parse_error") from error
        except PyPdfError as error:
            raise IngestionError(FailureReason.CORRUPT, "pdf_open_failed") from error

        if reader.is_encrypted:
            raise IngestionError(FailureReason.ENCRYPTED, "pdf_encrypted")

        blocks: list[Block] = []
        for index, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except DependencyError as error:
                # A page using an optional codec pypdf cannot handle (e.g. CCITTFaxDecode).
                # Report the whole file as unextractable so the user is told, rather than
                # publishing a silently truncated text layer.
                raise IngestionError(
                    FailureReason.EXTRACTION_FAILED, "pdf_missing_codec"
                ) from error
            except PyPdfError as error:
                raise IngestionError(
                    FailureReason.EXTRACTION_FAILED, "pdf_page_extract_failed"
                ) from error
            normalized = _normalize(text)
            if normalized:
                blocks.append(Block(kind=BlockKind.PARAGRAPH, text=normalized, page=index))

        if not blocks:
            # A parseable PDF with no extractable text (scan without OCR, or a drawing-only
            # file). Report it so the user can convert it to a text layer instead of seeing
            # later answers with no citations into this file.
            raise IngestionError(FailureReason.EMPTY_DOCUMENT, "no_text_layer")

        return ParsedDocument(meta=meta, blocks=tuple(blocks))


def _normalize(text: str) -> str:
    """Collapse pypdf's per-page output to one stripped string.

    pypdf emits raw page text with newlines between glyphs runs; the chunker normalises
    whitespace further, so here we only drop trailing/leading whitespace and squash pure
    whitespace lines. A blank page becomes the empty string.
    """
    lines = [line.strip() for line in text.splitlines()]
    return " ".join(line for line in lines if line)
