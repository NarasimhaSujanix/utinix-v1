"""The OCR service (deploy/lens/ocr/service.py) without Paddle: its status codes are the
contract `HttpOcrReader` reads, so each is pinned here against fake readers on loopback."""

from __future__ import annotations

import asyncio
import http.client
import importlib.util
import io
import json
import sys
import threading
from collections.abc import Callable, Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

_SCRIPT = Path(__file__).resolve().parents[4] / "deploy" / "lens" / "ocr" / "service.py"
SECRET = "Aadhaar 1234 5678 9012 of Ravi Kumar"  # noqa: S105 - fake PII, not a credential


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("lens_ocr_service", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["lens_ocr_service"] = module
    spec.loader.exec_module(module)
    return module


service = _load()


def _png(mode: str = "RGB", size: tuple[int, int] = (40, 20), **save: Any) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, "white" if mode != "RGBA" else (0, 0, 0, 0)).save(out, "PNG", **save)
    return out.getvalue()


def _reader(
    predict: Callable[[Any], dict[str, Any]],
    check: Callable[[Any], None] = lambda _: None,
    *,
    queue: int = 4,
    on_broken: Callable[[], None] | None = None,
) -> Any:
    return service.Reader("ocr_lite", lambda: predict, check, queue, on_broken)


# ------------------------------------------------------------------------------ the picture


def test_a_picture_becomes_bgr_pixels() -> None:
    out = io.BytesIO()
    Image.new("RGB", (4, 2), (255, 0, 0)).save(out, "PNG")
    pixels = service.decode(out.getvalue())
    assert pixels.shape == (2, 4, 3)
    assert pixels[0, 0].tolist() == [0, 0, 255]


def test_clear_pixels_are_paper_not_black() -> None:
    assert service.decode(_png("RGBA"))[0, 0].tolist() == [255, 255, 255]


def test_a_phone_photo_is_turned_upright() -> None:
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6  # the camera was held on its side
    Image.new("RGB", (40, 20), "white").save(out, "JPEG", exif=exif)
    assert service.decode(out.getvalue()).shape[:2] == (40, 20)


@pytest.mark.parametrize(
    "body", [b"", b"not a picture", _png()[:30], b"GIF89a" + b"\x00" * 50, b"%PDF-1.7"]
)
def test_what_is_not_a_png_or_jpeg_is_unreadable(body: bytes) -> None:
    with pytest.raises(service.Unreadable):
        service.decode(body)


def test_a_picture_with_too_many_pixels_is_refused_before_it_is_decoded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service, "MAX_PIXELS", 100)
    with pytest.raises(service.Unreadable, match="too_many_pixels"):
        service.decode(_png(size=(20, 20)))


# ------------------------------------------------------------------------------- one reader


def test_a_page_the_model_fails_on_is_unreadable_when_the_model_still_works() -> None:
    def predict(picture: Any) -> dict[str, Any]:
        raise RuntimeError(SECRET)

    with pytest.raises(service.Unreadable) as caught:
        _reader(predict).read(object())
    assert str(caught.value) == "RuntimeError"  # the type, never the message (I-1)


def test_running_out_of_memory_is_unavailable_and_the_reader_stays_in_service() -> None:
    calls: list[int] = []

    def predict(picture: Any) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            raise MemoryError(SECRET)
        return {"lines": []}

    reader = _reader(predict)
    with pytest.raises(service.Unavailable) as caught:  # 503: the caller tries again later
        reader.read(object())
    assert str(caught.value) == "memory"
    assert not reader.broken
    assert reader.read(object()) == {"lines": []}  # the same page reads once memory is free


def test_a_model_that_no_longer_works_is_unavailable_not_a_bad_page() -> None:
    broken: list[bool] = []

    def fail(_: Any) -> Any:
        raise RuntimeError(SECRET)

    reader = _reader(fail, fail, on_broken=lambda: broken.append(True))
    with pytest.raises(service.Unavailable):
        reader.read(object())
    assert broken == [True]
    assert reader.broken
    with pytest.raises(service.Unavailable):  # and it is not asked again
        reader.read(object())
    assert broken == [True]


def test_an_outside_failure_may_pass() -> None:
    answers: list[Any] = [RuntimeError("down"), {"ok": 1}]

    def predict(_: Any) -> dict[str, Any]:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def check(_: Any) -> None:
        raise ConnectionError

    reader = _reader(predict, check)  # no on_broken: vLLM, which may come back
    with pytest.raises(service.Unavailable):
        reader.read(object())
    assert reader.read(object()) == {"ok": 1}


def test_a_full_queue_sheds_load_and_frees_its_place_afterwards() -> None:
    entered, release = threading.Event(), threading.Event()

    def predict(_: Any) -> dict[str, Any]:
        entered.set()
        release.wait(5)
        return {}

    reader = _reader(predict, queue=0)
    first = threading.Thread(target=reader.read, args=(object(),))
    first.start()
    assert entered.wait(5)
    with pytest.raises(service.Unavailable, match="busy"):
        reader.read(object())
    release.set()
    first.join(5)
    assert reader.read(object()) == {}


def test_every_page_of_a_model_runs_on_the_same_thread() -> None:
    seen: set[int] = set()

    def predict(_: Any) -> dict[str, Any]:
        seen.add(threading.get_ident())
        return {}

    reader = _reader(predict)
    callers = [threading.Thread(target=reader.read, args=(object(),)) for _ in range(4)]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(5)
    assert len(seen) == 1
    assert threading.get_ident() not in seen


def test_warming_up_reads_a_page_with_text_and_survives_a_reader_that_is_down(
    capsys: pytest.CaptureFixture[str],
) -> None:
    good, down = _Fake({}), _Fake(service.Unavailable("model"))
    good.name, down.name = "ocr_lite", "ocr_vlm"
    service.warm({"/ocr_lite": good, "/ocr_vlm": down})
    page = good.pictures[0]
    assert page.shape == (600, 1000, 3)
    assert 0 < (page < 128).mean() < 0.2  # dark text on white paper
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(e["reader"], e["error"]) for e in events] == [("ocr_lite", ""), ("ocr_vlm", "model")]


# ----------------------------------------------------------------------------- over HTTP


class _Fake:
    broken = False
    name = "fake"

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.pictures: list[Any] = []

    def read(self, picture: Any) -> dict[str, Any]:
        self.pictures.append(picture)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def serve() -> Iterator[Callable[[Any], http.client.HTTPConnection]]:
    servers: list[ThreadingHTTPServer] = []
    connections: list[http.client.HTTPConnection] = []

    def start(reader: Any) -> http.client.HTTPConnection:
        handler = service.make_handler({"/ocr_lite": reader})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        connections.append(http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5))
        return connections[-1]

    yield start
    for connection in connections:
        connection.close()
    for server in servers:
        server.shutdown()
        server.server_close()


def _post(
    connection: http.client.HTTPConnection, body: bytes = b"", path: str = "/ocr_lite"
) -> tuple[int, Any]:
    connection.request("POST", path, body=body)
    response = connection.getresponse()
    return response.status, json.loads(response.read())


def test_a_page_is_answered_with_the_readers_result_as_json(
    serve: Callable[[Any], http.client.HTTPConnection], capsys: pytest.CaptureFixture[str]
) -> None:
    reader = _Fake({"rec_texts": [SECRET], "rec_scores": np.array([0.5]), "width": np.int64(40)})
    connection = serve(reader)
    status, body = _post(connection, _png())
    assert status == 200
    assert body == {"rec_texts": [SECRET], "rec_scores": [0.5], "width": 40}
    assert reader.pictures[0].shape == (20, 40, 3)
    assert _post(connection, _png())[0] == 200  # the connection is kept
    logged = capsys.readouterr()
    assert "Ravi" not in logged.out + logged.err
    assert json.loads(logged.out.splitlines()[0])["status"] == 200


@pytest.mark.parametrize(
    ("answer", "status"),
    [(service.Unreadable("RuntimeError"), 422), (service.Unavailable("busy"), 503)],
)
def test_a_bad_page_and_a_down_reader_have_their_own_status(
    serve: Callable[[Any], http.client.HTTPConnection], answer: Exception, status: int
) -> None:
    got, body = _post(serve(_Fake(answer)), _png())
    assert got == status
    assert set(body) == {"error"}  # a fixed word; the reason is in the service's own log


def test_a_broken_picture_never_reaches_the_reader(
    serve: Callable[[Any], http.client.HTTPConnection],
) -> None:
    reader = _Fake({})
    assert _post(serve(reader), b"not a picture")[0] == 422
    assert reader.pictures == []


def test_an_oversized_body_is_refused_from_its_length(
    serve: Callable[[Any], http.client.HTTPConnection], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "MAX_BODY_BYTES", 100)
    reader = _Fake({})
    assert _post(serve(reader), b"x" * 101)[0] == 413
    assert reader.pictures == []


def test_other_paths_and_a_missing_length_are_refused(
    serve: Callable[[Any], http.client.HTTPConnection],
) -> None:
    assert _post(serve(_Fake({})), _png(), "/other")[0] == 404
    connection = serve(_Fake({}))
    connection.putrequest("POST", "/ocr_lite")
    connection.endheaders()
    assert connection.getresponse().status == 411


def test_health_says_when_a_reader_is_broken(
    serve: Callable[[Any], http.client.HTTPConnection],
) -> None:
    reader = _Fake({})
    connection = serve(reader)
    connection.request("GET", "/healthz")
    response = connection.getresponse()
    assert (response.status, json.loads(response.read())) == (200, {"ocr_lite": True})
    reader.broken = True
    connection.request("GET", "/healthz")
    response = connection.getresponse()
    assert (response.status, json.loads(response.read())) == (503, {"ocr_lite": False})


# ------------------------------------------------------------------- handwriting and stuck text


def _page(*regions: tuple[str, str]) -> dict[str, Any]:
    return {
        "width": 1000,
        "height": 1000,
        "parsing_res_list": [
            {
                "block_label": label,
                "block_content": text,
                "block_bbox": [0, 10 * i, 900, 10 * i + 9],
            }
            for i, (label, text) in enumerate(regions)
        ],
    }


class _Model:
    """A page model that answers each kind of call from a script and notes what it was asked."""

    def __init__(self, layout: dict[str, Any], whole: str = "", retries: Any = ()) -> None:
        self.layout, self.whole, self.retries = layout, whole, list(retries)
        self.asked: list[str] = []

    def __call__(self, _: Any, **options: Any) -> dict[str, Any]:
        if options.get("use_layout_detection") is False:
            assert options["prompt_label"] == "ocr"
            self.asked.append("whole")
            return _page(("ocr", self.whole))
        assert options["use_ocr_for_image_block"] is True
        if "repetition_penalty" in options:
            self.asked.append("retry")
            return self.retries.pop(0)
        self.asked.append("layout")
        return self.layout


def _texts(page: dict[str, Any]) -> list[str]:
    return [region["block_content"] for region in page["parsing_res_list"]]


PRINT = "The approver must be at least one level above the requester."
GARBAGE = " $$ \\begin{array}{l} \\overrightarrow{a}+\\frac{3}{2} \\end{array} $$ "
STUCK = "2.2 Billed units: " + "2." * 2000


def test_a_printed_page_is_read_once() -> None:
    model = _Model(_page(("text", PRINT), ("table", "<table><tr><td>1</td></tr></table>")))
    assert service.read_page(model, None) is model.layout
    assert model.asked == ["layout"]


def test_handwriting_taken_for_formulas_is_read_again_as_a_whole_page() -> None:
    hand = "हमारे इलाके में सुबह से बिजली नहीं है कृपया जल्दी ठीक करें"
    model = _Model(_page(("text", "हमारे"), *[("display_formula", GARBAGE)] * 4), hand)
    page = service.read_page(model, None)
    assert _texts(page) == [hand]
    assert page["parsing_res_list"][0]["block_label"] == "text"


def test_a_page_whose_layout_finds_no_text_is_read_again_as_a_whole_page() -> None:
    model = _Model(_page(("image", "")), "Note: meter replaced on 3 March")
    assert _texts(service.read_page(model, None)) == ["Note: meter replaced on 3 March"]


def test_real_formulas_keep_the_layout_reading() -> None:
    layout = _page(("text", PRINT), *[("display_formula", GARBAGE)] * 4)
    model = _Model(layout, PRINT + GARBAGE * 4)
    assert service.read_page(model, None) is layout
    assert model.asked == ["layout", "whole"]


def test_words_are_kept_over_formulas_the_whole_page_does_not_show() -> None:
    layout = _page(("text", PRINT), *[("display_formula", GARBAGE)] * 4)
    model = _Model(layout, PRINT + " Approved.")
    assert _texts(service.read_page(model, None)) == [PRINT + " Approved."]


def test_a_whole_page_reading_with_less_text_is_not_taken() -> None:
    layout = _page(("text", PRINT), *[("display_formula", GARBAGE)] * 4)
    assert service.read_page(_Model(layout, PRINT[:20]), None) is layout


def test_a_letter_seen_in_a_logo_is_not_a_page_of_text() -> None:
    layout = _page(("image", ""))
    assert service.read_page(_Model(layout, "O"), None) is layout


def test_a_page_with_a_table_keeps_its_layout() -> None:
    layout = _page(("table", "<table><tr><td>1</td></tr></table>"), *[("formula", GARBAGE)] * 4)
    model = _Model(layout, PRINT * 9)
    assert service.read_page(model, None) is layout


@pytest.mark.parametrize("run", [STUCK, " ".join(map(str, range(1, 1040))), "abc " * 300])
def test_a_region_that_ran_on_is_replaced_from_a_retry(run: str) -> None:
    model = _Model(
        _page(("text", PRINT), ("text", run)),
        retries=[_page(("text", "not used"), ("text", "2.2 Billed units: energy billed."))],
    )
    page = service.read_page(model, None)
    assert _texts(page) == [PRINT, "2.2 Billed units: energy billed."]


def test_a_region_still_running_on_after_the_retries_is_left_for_the_gate() -> None:
    model = _Model(_page(("text", STUCK)), whole=STUCK, retries=[_page(("text", STUCK))] * 2)
    assert _texts(service.read_page(model, None)) == [STUCK]
    assert model.asked.count("retry") == 2


def test_a_retry_with_another_layout_is_not_mixed_in() -> None:
    model = _Model(_page(("text", PRINT), ("text", STUCK)), retries=[_page(("text", "x"))] * 2)
    assert _texts(service.read_page(model, None)) == [PRINT, STUCK]


@pytest.mark.parametrize("again", ["", "2.2 Billed"])
def test_a_retry_that_says_less_than_the_region_did_is_not_taken(again: str) -> None:
    model = _Model(_page(("text", PRINT), ("text", STUCK)), retries=[])
    model.retries = [_page(("text", PRINT), ("text", again)) for _ in range(2)]
    assert _texts(service.read_page(model, None)) == [PRINT, STUCK]


def test_a_retry_whose_regions_lie_elsewhere_is_not_mixed_in() -> None:
    moved = _page(("text", PRINT), ("text", "Another part of the page, read well."))
    moved["parsing_res_list"][1]["block_bbox"] = [0, 500, 900, 600]
    model = _Model(_page(("text", PRINT), ("text", STUCK)), retries=[moved, moved])
    assert _texts(service.read_page(model, None)) == [PRINT, STUCK]


@pytest.mark.parametrize("column", ["0.00\n" * 80, "\n".join(map(str, range(1, 200)))])
def test_a_column_of_amounts_or_serial_numbers_is_not_read_again(column: str) -> None:
    model = _Model(_page(("text", "Arrears by consumer\n" + column)))
    assert service.read_page(model, None) is model.layout
    assert model.asked == ["layout"]


@pytest.mark.parametrize("text", [STUCK, ""])
def test_a_failed_extra_reading_leaves_the_first_one(text: str) -> None:
    first = _page(("text" if text else "image", text))

    def model(_: Any, **options: Any) -> dict[str, Any]:
        if "repetition_penalty" in options or options.get("use_layout_detection") is False:
            raise RuntimeError("vllm")
        return first

    assert service.read_page(model, None) is first


def test_out_of_memory_in_an_extra_reading_is_still_the_services_state() -> None:
    def model(_: Any, **options: Any) -> dict[str, Any]:
        if "repetition_penalty" in options:
            raise MemoryError
        return _page(("text", STUCK))

    with pytest.raises(MemoryError):
        service.read_page(model, None)


def test_no_extra_reading_is_started_late(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter([0.0, service.ANSWER_SECONDS / 2])
    monkeypatch.setattr(service.time, "monotonic", lambda: next(clock))
    model = _Model(_page(("text", STUCK)))
    assert service.read_page(model, None) is model.layout
    assert model.asked == ["layout"]


def test_a_whole_page_reading_that_goes_round_is_not_taken() -> None:
    layout = _page(("text", PRINT), *[("display_formula", GARBAGE)] * 4)
    turns = (PRINT + "\nThe deposit is refunded when the connection is closed.\n") * 30
    assert service.read_page(_Model(layout, turns), None) is layout


def test_dot_leaders_and_long_text_have_not_run_on() -> None:
    contents = "1. Scope " + ". " * 300 + "4"
    prose = " ".join(f"Clause {n} sets the limit for case {n * 7}." for n in range(80))
    assert not service.ran_on("table of contents " + "." * 500)
    assert not service.ran_on(contents)
    assert not service.ran_on(prose)


# --------------------------------------------------------------------------- the ONNX engine


def test_onnx_uses_the_onnx_weights_and_a_thread_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCR_ENGINE", "onnxruntime")
    monkeypatch.setenv("OCR_MODELS", "/m")
    monkeypatch.setenv("OCR_CPU_THREADS", "4")
    assert service._weights("PP-OCRv5_server_det") == "/m/PP-OCRv5_server_det_onnx"
    options = service._device()
    assert options["engine"] == "onnxruntime"
    assert options["engine_config"]["intra_op_num_threads"] == 4


def test_each_engine_has_its_line_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCR_ENGINE", "onnxruntime")
    assert service._line_models() == ("PP-OCRv5_mobile_det", "en_PP-OCRv5_mobile_rec")
    monkeypatch.setenv("OCR_ENGINE", "paddle")
    assert service._line_models() == ("PP-OCRv5_server_det", "PP-OCRv5_server_rec")


def test_paddle_is_the_default_engine_and_others_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    monkeypatch.setenv("OCR_MODELS", "/m")
    assert service._weights("PP-DocLayoutV4") == "/m/PP-DocLayoutV4"
    assert "engine" not in service._device()
    monkeypatch.setenv("OCR_ENGINE", "torch")
    with pytest.raises(ValueError, match="OCR_ENGINE"):
        service._device()


# ------------------------------------------------------------------ how sure the model was


def _answer(*logprobs: float) -> Any:
    tokens = [SimpleNamespace(token=SECRET, logprob=value) for value in logprobs]
    return SimpleNamespace(choices=[SimpleNamespace(logprobs=SimpleNamespace(content=tokens))])


def _asked(certainty: Any, *answers: Any) -> list[dict[str, Any]]:
    """Send one chat completion per answer through the counter; the arguments vLLM was sent."""
    sent: list[dict[str, Any]] = []
    left = list(answers)

    async def create(_: object, **options: Any) -> Any:
        sent.append(options)
        return left.pop(0)

    async def ask() -> None:
        for expected in answers:
            assert await certainty.counted(create)(None, model="vlm") is expected

    asyncio.run(ask())
    return sent


def test_the_tokens_the_model_doubted_are_counted_per_reading() -> None:
    certainty = service.Certainty()

    sent = _asked(certainty, _answer(-0.01, -0.02), _answer(-0.9, -0.1))

    assert [options["logprobs"] for options in sent] == [True, True]
    assert certainty.take() == {"tokens": 4, "unsure": 1}  # numbers only: no token, no text
    assert certainty.take() is None  # the next reading starts from nothing


def test_a_server_that_gives_no_probabilities_reports_nothing() -> None:
    certainty = service.Certainty()
    _asked(certainty, SimpleNamespace(choices=[SimpleNamespace(logprobs=None)]))
    assert certainty.take() is None


def test_a_region_taken_from_a_retry_brings_the_retrys_certainty() -> None:
    stuck = {**_page(("text", "Read this. " + "1.1." * 200)), "certainty": {"tokens": 4000}}
    again = {**_page(("text", "Read this. And this too.")), "certainty": {"tokens": 20}}
    page = service.read_page(_Model(stuck, retries=[again]), None)
    assert _texts(page) == ["Read this. And this too."]
    assert page["certainty"] == {"tokens": 20}


def _build_vlm(monkeypatch: pytest.MonkeyPatch, create: Any) -> Any:
    """`build_vlm` with stand-ins for its two libraries. `create` answers the client's calls."""

    class AsyncCompletions:
        async def create(self, **options: Any) -> Any:
            return await create(self, **options)

    class AsyncOpenAI:
        def __init__(self, *, base_url: str, api_key: str) -> None:
            self.chat = SimpleNamespace(completions=base_url)

    class PaddleOCRVL:
        def __init__(self, **_: Any) -> None: ...

        def predict(self, picture: Any, **_: Any) -> list[Any]:
            messages = [{"role": "user", "content": [{"type": "text", "text": "OCR:"}]}]
            call: Any = AsyncCompletions.create  # as patched by `build_vlm`
            try:
                answer = asyncio.run(call("first", model="vlm", messages=messages))
            except Exception:  # noqa: BLE001 - as PaddleX does
                raise RuntimeError("wrapped") from None
            text = answer.choices[0].message.content
            return [SimpleNamespace(json={"res": _page(("text", text))})]

    modules: dict[str, dict[str, Any]] = {
        "openai": {"AsyncOpenAI": AsyncOpenAI},
        "openai.resources": {},
        "openai.resources.chat": {},
        "openai.resources.chat.completions": {"AsyncCompletions": AsyncCompletions},
        "paddleocr": {"PaddleOCRVL": PaddleOCRVL},
    }
    for name, names in modules.items():
        module = ModuleType(name)
        module.__dict__.update(names)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setenv("OCR_VLM_URL", "http://vlm:8118/v1")
    return service.build_vlm()


def test_the_vision_reader_asks_for_and_returns_its_certainty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def create(client: object, **options: Any) -> Any:
        assert options["logprobs"] is True
        return _said(ENGLISH, -0.9, tokens=2)

    monkeypatch.delenv("OCR_INDIC_URL", raising=False)
    read = _build_vlm(monkeypatch, create)
    for _ in range(2):  # each page starts from nothing
        assert read(None)["certainty"] == {"tokens": 2, "unsure": 2}


# ------------------------------------------------------------------------ the second reader

HINDI = "बिजली का बिल हर महीने की दस तारीख तक जमा करना होगा"
GUJARATI = "વીજળીનું બિલ દર મહિનાની દસમી તારીખ સુધીમાં ભરવાનું રહેશે"
ODIA = "ବିଦ୍ୟୁତ ବିଲ ପ୍ରତି ମାସ ଦଶ ତାରିଖ ସୁଦ୍ଧା ଦେବାକୁ ହେବ"
ENGLISH = "The bill is due on the tenth of every month"
SURE, DOUBTFUL, LOST = -0.05, -0.4, -1.1
"""Mean token log-probabilities: read well, read with doubt, and made up from handwriting."""


def _said(text: str, sure: float = SURE, *, tokens: int = 60, finish: str = "stop") -> Any:
    content = [SimpleNamespace(token=SECRET, logprob=sure)] * tokens
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=text),
                logprobs=SimpleNamespace(content=content),
                finish_reason=finish,
            )
        ]
    )


def _two(first: Any, second: Any, prompt: str = "OCR:") -> tuple[Any, list[dict[str, Any]], Any]:
    """The answer of both readers together, what the second was sent, and the helper itself."""
    sent: list[dict[str, Any]] = []

    async def create(client: object, **options: Any) -> Any:
        if client != "second":
            return first
        sent.append(options)
        if isinstance(second, Exception):
            raise second
        return second

    helper = service.SecondReader("second", "indic")
    picture = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}
    messages = [{"role": "user", "content": [picture, {"type": "text", "text": prompt}]}]
    ask = helper.helping(create)
    answer = asyncio.run(ask("first", model="vlm", messages=messages, temperature=0))
    return answer, sent, helper


def test_a_script_the_first_reader_takes_for_another_is_read_by_the_second() -> None:
    second = _said(GUJARATI)
    answer, sent, helper = _two(_said(HINDI, DOUBTFUL), second)
    assert answer is second
    assert (sent[0]["model"], sent[0]["temperature"]) == ("indic", 0)  # the same request, else
    assert sent[0]["messages"][0]["content"][0]["type"] == "image_url"
    assert helper.take() == {"asked": 1, "taken": 1}
    assert helper.take() == {"asked": 0, "taken": 0}


@pytest.mark.parametrize("text", [ENGLISH, HINDI])
def test_a_page_the_first_reader_is_sure_of_is_never_sent_twice(text: str) -> None:
    first = _said(text)
    answer, sent, _ = _two(first, _said(GUJARATI))
    assert answer is first
    assert sent == []


def test_a_script_the_first_reader_is_weak_in_is_asked_about_however_sure_it_is() -> None:
    second = _said(ODIA)
    assert _two(_said(ODIA), second)[0] is second
    # In Gujarati both see the script, and the first reads it better when it sees it.
    first = _said(GUJARATI)
    answer, sent, _ = _two(first, _said(GUJARATI))
    assert (answer is first, len(sent)) == (True, 1)


@pytest.mark.parametrize("prompt", ["Table Recognition:", "Formula Recognition:"])
def test_tables_and_formulas_stay_with_the_first_reader(prompt: str) -> None:
    first = _said(HINDI, DOUBTFUL)
    answer, sent, _ = _two(first, _said(GUJARATI), prompt)
    assert (answer is first, sent) == (True, [])


@pytest.mark.parametrize("tokens", [20, 60])
def test_handwriting_the_second_reader_makes_up_a_script_for_is_not_taken(tokens: int) -> None:
    """It was not trained on handwriting: Hindi words come back as Gujarati ones."""
    first = _said(HINDI, DOUBTFUL, tokens=tokens)
    assert _two(first, _said(GUJARATI, LOST))[0] is first


def test_a_short_piece_needs_a_surer_second_reading_than_a_paragraph() -> None:
    second = _said(GUJARATI, -0.5)
    short, long = _said(HINDI, DOUBTFUL, tokens=20), _said(HINDI, DOUBTFUL, tokens=60)
    assert _two(short, second)[0] is short
    assert _two(long, second)[0] is second


def test_a_reading_that_ran_on_gives_way_to_one_that_did_not() -> None:
    stuck, whole = _said(ENGLISH, finish="length"), _said(ENGLISH)
    assert _two(stuck, whole)[0] is whole
    assert _two(_said("lorem " * 100), whole)[0] is whole
    assert _two(stuck, _said(GUJARATI, finish="length"))[0] is not stuck  # the right script
    doubted = _said(HINDI, DOUBTFUL)
    assert _two(doubted, _said(GUJARATI, finish="length"))[0] is doubted
    assert _two(stuck, _said("- - -"))[0] is stuck  # nothing was read


def test_another_common_script_is_no_reason_to_change_reader() -> None:
    first = _said(HINDI, DOUBTFUL)
    assert _two(first, _said(ENGLISH))[0] is first


class _Refused(Exception):
    status_code = 400


class _Down(Exception):
    """A connection error: it has no status."""


def test_a_region_the_second_reader_refuses_keeps_its_first_reading() -> None:
    first = _said(HINDI, DOUBTFUL)
    answer, _, helper = _two(first, _Refused(SECRET))
    assert answer is first
    assert helper.take() == {"asked": 1, "taken": 0}


def test_a_second_reader_that_is_down_is_an_outage_not_a_worse_reading() -> None:
    """The page is tried again later. Kept, it would be stored wrong with nothing to show it."""
    with pytest.raises(_Down):
        _two(_said(HINDI, DOUBTFUL), _Down())


def test_an_answer_with_no_probabilities_is_left_alone() -> None:
    first = _said(HINDI, tokens=0)
    assert _two(first, _said(GUJARATI))[0] is first
    doubted = _said(HINDI, DOUBTFUL)
    assert _two(doubted, _said(GUJARATI, tokens=0))[0] is doubted


def test_the_doubts_counted_are_those_of_the_reading_that_was_kept() -> None:
    certainty, helper = service.Certainty(), service.SecondReader("second", "indic")

    async def create(client: object, **options: Any) -> Any:
        assert options["logprobs"] is True
        return _said(GUJARATI, tokens=40) if client == "second" else _said(HINDI, -0.9)

    content = [{"type": "text", "text": "OCR:"}]
    ask = certainty.counted(helper.helping(create))
    asyncio.run(ask("first", model="vlm", messages=[{"role": "user", "content": content}]))
    assert certainty.take() == {"tokens": 40, "unsure": 0}


def test_a_word_never_replaces_a_paragraph() -> None:
    paragraph = _said(f"{ENGLISH}. " * 8, -0.2, tokens=300)
    assert _two(paragraph, _said("ક", -0.1, tokens=1))[0] is paragraph
    cut = _said(f"{ENGLISH}. {HINDI}. " * 3, finish="length")
    assert _two(cut, _said("Page", -0.1, tokens=1))[0] is cut


@pytest.mark.parametrize("status", [401, 404, 429, 503])
def test_a_server_that_is_wrongly_set_up_or_busy_is_not_passed_over(status: int) -> None:
    error = _Refused(SECRET)
    error.status_code = status
    with pytest.raises(_Refused):
        _two(_said(HINDI, DOUBTFUL), error)


def test_the_page_waits_for_a_second_reader_that_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its own health check may pass: a timeout is no reason to call the page unreadable."""
    down = [True]

    async def create(client: object, **options: Any) -> Any:
        if client != "http://indic:8118/v1":
            return _said(HINDI, DOUBTFUL)
        if down[0]:
            raise _Down
        return _said(GUJARATI)

    monkeypatch.setenv("OCR_INDIC_URL", "http://indic:8118/v1")
    reader = _reader(_build_vlm(monkeypatch, create))
    with pytest.raises(service.Unavailable, match="second_reader"):
        reader.read(None)
    down[0] = False
    assert _texts(reader.read(None)) == [GUJARATI]


def test_an_outage_in_an_extra_reading_makes_the_page_wait_too() -> None:
    def predict(_: Any, **options: Any) -> dict[str, Any]:
        if "repetition_penalty" in options:
            raise service.Unavailable("second_reader")
        return _page(("text", STUCK))

    with pytest.raises(service.Unavailable):
        service.read_page(predict, None)


def test_health_of_the_vision_reader_is_that_of_every_server_it_uses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(service, "_ask_health", asked.append)
    monkeypatch.setenv("OCR_VLM_URL", "http://vlm:8118/v1")
    monkeypatch.delenv("OCR_INDIC_URL", raising=False)
    service.check_vlm(None)
    assert asked == ["http://vlm:8118/v1"]
    monkeypatch.setenv("OCR_INDIC_URL", "http://indic:8000/v1")
    service.check_vlm(None)
    assert asked[1:] == ["http://vlm:8118/v1", "http://indic:8000/v1"]
