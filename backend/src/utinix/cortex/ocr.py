"""The HTTP client to the OCR service (``deploy/lens/ocr``): one page picture in, the reader's
own JSON out.

The service holds two readers: ``ocr_lite`` (line OCR, PP-OCRv5) and ``ocr`` (the page-level
vision model, PaddleOCR-VL, whose tokens a vLLM server makes). It is not in the vLLM catalogue
because it does not speak vLLM's API; its address is the deployment's to set.

Rules this client keeps, the same as `client.py`'s:
- Every call has a deadline, and no call is retried here: the caller owns retries.
- An outage (`ModelUnavailable`, `ModelTimeout`, `ModelOverloaded`) is never mixed up with a
  page the reader could not read (`InvalidModelOutput`): the first is retried, the second is
  that reader failing on that page.
- A page picture and the text read from it are pre-mask content (I-6). They travel to the
  configured address only, never through a proxy from the environment, and neither is logged
  or put in an error (I-1).
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Final
from urllib.parse import urlsplit

import httpx

from utinix.cortex.errors import (
    CortexError,
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
)
from utinix.cortex.ports import CallObserver, CallRecord, OcrReader, Outcome
from utinix.cortex.telemetry import PulseObserver

MAX_REPLY_BYTES: Final = 16 * 1024**2
"""A dense page is about 100 KB of JSON. More is a broken reader, refused before it is held."""
DEFAULT_TIMEOUT_S: Final = 120.0
"""Per page, queueing in the service included. The vision model stops at its token limit well
inside this; the job's own deadline applies above it."""
_PATHS: Final[dict[OcrReader, str]] = {"ocr": "ocr_vlm", "ocr_lite": "ocr_lite"}
_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg"})


def _base_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("the OCR service address must be an http or https URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("the OCR service address must be a plain URL: no login, query or fragment")
    return url.rstrip("/")


class HttpOcrReader:
    """Implements ``OcrReaderPort`` against the OCR service."""

    def __init__(
        self,
        base_url: str,
        *,
        http: httpx.AsyncClient | None = None,
        observer: CallObserver | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self._base = _base_url(base_url)
        self._http = http or httpx.AsyncClient(
            timeout=httpx.Timeout(connect=2.0, read=None, write=30.0, pool=5.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
            trust_env=False,  # never a proxy from the environment: the body is pre-mask content
        )
        self._owns_http = http is None
        self._observer = observer or PulseObserver()
        self._timeout_s = timeout_s

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def read(self, image: bytes, *, reader: OcrReader, media_type: str) -> object:
        """The reader's reply for one page, as parsed JSON. Its shape is not checked here."""
        if media_type not in _MEDIA_TYPES:
            raise ValueError("OCR reads PNG and JPEG pictures")
        started = time.perf_counter()
        outcome: Outcome = "cancelled"  # what stays when the caller cancels
        try:
            reply = await self._call(image, reader, media_type)
        except CortexError as error:
            outcome = error.outcome
            raise
        else:
            outcome = "ok"
            return reply
        finally:
            self._observer.record(
                CallRecord(
                    alias=reader,
                    model=reader,
                    outcome=outcome,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    items=1,
                )
            )

    async def _call(self, image: bytes, reader: OcrReader, media_type: str) -> object:
        try:
            async with asyncio.timeout(self._timeout_s):
                status, body = await self._post(image, reader, media_type)
        except (TimeoutError, httpx.TimeoutException):
            raise ModelTimeout(f"{reader} did not answer in time") from None
        except httpx.HTTPError as error:
            raise ModelUnavailable(f"{reader} is unreachable ({type(error).__name__})") from None
        # The body of an error may hold page text, so only the status code is kept.
        if status in (429, 503):
            raise ModelOverloaded(f"{reader} shed load ({status})")
        if status == 422:
            raise InvalidModelOutput(f"{reader} could not read the page")
        if status != 200:
            raise ModelUnavailable(f"{reader} answered HTTP {status}")
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            pass
        # Outside the handler: a JSON error holds the document it was decoding (I-1).
        raise InvalidModelOutput(f"{reader} did not answer with JSON")

    async def _post(self, image: bytes, reader: OcrReader, media_type: str) -> tuple[int, bytes]:
        async with self._http.stream(
            "POST",
            f"{self._base}/{_PATHS[reader]}",
            content=image,
            headers={"Content-Type": media_type},
        ) as response:
            if response.status_code != 200:
                return response.status_code, b""
            body = bytearray()
            async for piece in response.aiter_bytes():
                body += piece
                if len(body) > MAX_REPLY_BYTES:
                    raise InvalidModelOutput(f"{reader} answered with too much")
            return response.status_code, bytes(body)
