"""Routing: detected type in, ordered candidate handlers out."""

from __future__ import annotations

from utinix.lens.internal.extractors.text import TextExtractor
from utinix.lens.internal.model import DocumentMeta, ParsedDocument
from utinix.lens.internal.registry import ExtractorRegistry


class _Claiming:
    """A handler that claims one type and parses nothing."""

    def __init__(self, media_type: str) -> None:
        self._media_type = media_type

    @property
    def media_types(self) -> frozenset[str]:
        return frozenset({self._media_type})

    def parse(self, payload: bytes, meta: DocumentMeta) -> ParsedDocument:
        return ParsedDocument(meta=meta, blocks=())


def test_resolve_returns_the_handler_claiming_the_type() -> None:
    extractor = TextExtractor()
    assert ExtractorRegistry((extractor,)).resolve("text/plain") == (extractor,)


def test_resolve_is_empty_for_an_unclaimed_type() -> None:
    assert ExtractorRegistry((TextExtractor(),)).resolve("application/pdf") == ()


def test_registry_preserves_registration_order_for_fallthrough() -> None:
    first, second = _Claiming("text/plain"), _Claiming("text/plain")
    assert ExtractorRegistry((first, second)).resolve("text/plain") == (first, second)


def test_an_empty_registry_resolves_nothing() -> None:
    assert ExtractorRegistry(()).resolve("text/plain") == ()


def test_supported_types_reports_every_claimed_type() -> None:
    registry = ExtractorRegistry((_Claiming("text/plain"), _Claiming("text/csv")))
    assert registry.supported_types() == frozenset({"text/plain", "text/csv"})
