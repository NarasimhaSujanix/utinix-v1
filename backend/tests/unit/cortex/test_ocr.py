"""HttpOcrReader against a scripted OCR service on httpx.MockTransport: no network, no model."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx
import pytest

from utinix.cortex import ocr
from utinix.cortex.errors import (
    CortexError,
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
)
from utinix.cortex.ocr import HttpOcrReader
from utinix.cortex.ports import OcrReader

from .conftest import Recorder

type Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]

SECRET = "Aadhaar 1234 5678 9012 of Ravi Kumar"  # noqa: S105 - fake PII, not a credential
PICTURE = b"\x89PNG picture of a page"


def make(
    handler: Handler, recorder: Recorder | None = None, *, timeout_s: float = 5.0
) -> HttpOcrReader:
    transport = httpx.MockTransport(handler)  # pyright: ignore[reportArgumentType] - it awaits an async handler
    http = httpx.AsyncClient(transport=transport)
    return HttpOcrReader("http://ocr:8119/", http=http, observer=recorder, timeout_s=timeout_s)


async def read(reader: HttpOcrReader, name: OcrReader = "ocr_lite") -> object:
    return await reader.read(PICTURE, reader=name, media_type="image/png")


@pytest.mark.parametrize(("name", "path"), [("ocr", "/ocr_vlm"), ("ocr_lite", "/ocr_lite")])
async def test_each_reader_has_its_path_and_gets_the_picture_as_it_is(
    recorder: Recorder, name: OcrReader, path: str
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"rec_texts": ["a"]})

    assert await read(make(handler, recorder), name) == {"rec_texts": ["a"]}
    assert (seen[0].method, str(seen[0].url)) == ("POST", f"http://ocr:8119{path}")
    assert seen[0].headers["content-type"] == "image/png"
    assert seen[0].content == PICTURE
    (call,) = recorder.calls
    assert (call.alias, call.outcome, call.items) == (name, "ok", 1)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (429, ModelOverloaded),
        (503, ModelOverloaded),
        (422, InvalidModelOutput),
        (400, ModelUnavailable),
        (404, ModelUnavailable),
        (500, ModelUnavailable),
        (302, ModelUnavailable),
    ],
)
async def test_a_status_is_a_typed_error_without_the_body(
    recorder: Recorder, status: int, error: type[CortexError]
) -> None:
    reader = make(lambda _: httpx.Response(status, text=SECRET), recorder)
    with pytest.raises(error) as caught:
        await read(reader)
    assert "Ravi" not in repr(caught.value)
    assert recorder.calls[0].outcome == caught.value.outcome


@pytest.mark.parametrize("body", [SECRET, "", '{"rec_texts": ["Ravi', "[" * 100_000])
async def test_a_reply_that_is_not_json_is_the_readers_failure_and_quotes_nothing(
    body: str,
) -> None:
    with pytest.raises(InvalidModelOutput) as caught:
        await read(make(lambda _: httpx.Response(200, text=body)))
    assert "Ravi" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


async def test_a_reply_is_refused_before_it_is_held_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ocr, "MAX_REPLY_BYTES", 1000)
    sent = 0

    async def pieces() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(100):
            sent += 1
            yield b"x" * 600

    with pytest.raises(InvalidModelOutput):
        await read(make(lambda _: httpx.Response(200, content=pieces())))
    assert sent < 100


async def test_an_unreachable_service_is_an_outage(recorder: Recorder) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(SECRET, request=request)

    with pytest.raises(ModelUnavailable) as caught:
        await read(make(handler, recorder))
    assert "Ravi" not in str(caught.value)
    assert recorder.calls[0].outcome == caught.value.outcome


async def test_a_slow_service_is_a_timeout(recorder: Recorder) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        raise AssertionError

    with pytest.raises(ModelTimeout):
        await read(make(handler, recorder, timeout_s=0.01))
    assert recorder.calls[0].outcome == ModelTimeout("x").outcome


async def test_a_cancelled_call_stays_cancelled_and_is_counted(recorder: Recorder) -> None:
    waiting = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        waiting.set()
        await asyncio.Event().wait()
        raise AssertionError

    task = asyncio.create_task(read(make(handler, recorder)))
    await waiting.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert recorder.calls[0].outcome == "cancelled"


async def test_only_pictures_are_sent() -> None:
    reader = make(lambda _: httpx.Response(200, text=json.dumps({})))
    with pytest.raises(ValueError, match="PNG and JPEG"):
        await reader.read(b"%PDF", reader="ocr", media_type="application/pdf")


@pytest.mark.parametrize(
    "url",
    ["", "ocr:8119", "ftp://ocr", "http://", "http://u:p@ocr", "http://ocr/?a=1", "http://ocr/#a"],
)
def test_an_address_that_is_not_a_plain_http_url_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="OCR service address"):
        HttpOcrReader(url)


async def test_a_proxy_in_the_environment_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[dict[str, object]] = []
    real = httpx.AsyncClient

    def record(**kwargs: object) -> httpx.AsyncClient:
        made.append(kwargs)
        return real()

    monkeypatch.setattr(ocr.httpx, "AsyncClient", record)
    reader = HttpOcrReader("http://ocr:8119")
    await reader.aclose()
    assert made[0]["trust_env"] is False
