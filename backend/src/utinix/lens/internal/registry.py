"""Detected media type -> the handlers that claim it, in registration order.

Order is the fallthrough policy: a specialised handler registered before a general one gets
first refusal, and the pipeline tries the next candidate when one raises. Adding a format is
registering a handler; it is never a change to the pipeline.
"""

from __future__ import annotations

from collections.abc import Sequence

from utinix.lens.ports import ExtractorPort


class ExtractorRegistry:
    """An immutable routing table over the handlers a deployment has enabled."""

    def __init__(self, extractors: Sequence[ExtractorPort]) -> None:
        self._extractors: tuple[ExtractorPort, ...] = tuple(extractors)

    def resolve(self, media_type: str) -> tuple[ExtractorPort, ...]:
        """Candidate handlers for `media_type`, best first. Empty means unroutable."""
        return tuple(
            extractor for extractor in self._extractors if media_type in extractor.media_types
        )

    def supported_types(self) -> frozenset[str]:
        """Every type some handler claims. Used to report capability, not to route."""
        return frozenset(
            media_type for extractor in self._extractors for media_type in extractor.media_types
        )
