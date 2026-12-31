"""The OCR service: one page picture in, PaddleOCR's own result out as JSON.

    POST /ocr_lite   line OCR (PP-OCRv5): text lines with scores and boxes
    POST /ocr_vlm    the page vision model (PaddleOCR-VL): regions in reading order
    GET  /healthz    200 while the service works; 503 once a model in it is broken

The body is the PNG or JPEG itself. `utinix.cortex.ocr.HttpOcrReader` is the only client, and
the status codes are its contract:

    200  the reader's result
    413  the body is over the size limit; 411 when no length is given; 400 when it is cut short
    422  this page cannot be read: a broken picture, or the reader failed on it. The caller
         tries its other reader. Never retried.
    503  the service cannot work now: busy, or a model is down. The caller tries again later.

422 and 503 must not be confused. A down model reported as 422 would refuse good documents for
good, so after any failure the reader is checked: only if it still works was it the page. A
model that runs in this process and no longer works is not coming back, so the process answers
503 and exits, and the container's restart policy starts a new one. vLLM may come back.

Each model is built and used on one thread of its own: Paddle on the CPU crashes when one
predictor is called from several threads. A page is decoded in memory and never written to
disk, and no text, filename or error message is logged: they are personal data not yet masked
(invariants I-1 and I-6). There is no authentication, so the port must never be published
beyond the Lens worker's private network.

Environment:
    OCR_DEVICE       `gpu:0` or `cpu` (default) for line OCR and layout detection
    OCR_CPU_THREADS  threads per CPU model (default 8)
    OCR_ENGINE       `onnxruntime`, or `paddle` (default). ONNX Runtime needs no Paddle and is
                     what an arm64 machine uses: Paddle's arm64 build took 92 s for one page
    OCR_MODELS       the folder of the weights (default /models; see ocr-weights.sha256)
    OCR_VLM_URL      the vLLM server of the vision model, e.g. http://vlm:8118/v1
    OCR_INDIC_URL    the vLLM server of the second reader (Indic-OCR), e.g. http://indic:8118/v1.
                     Not set: every region is read by the vision model alone
    OCR_QUEUE        pages that may wait per reader before 503 (default 32)
    OCR_PORT         default 8119

Runs on Python 3.10 (the PaddleOCR image) and later. Paddle is imported only when the models are
built, so the rest of this file is tested without it
(backend/tests/unit/scripts/test_ocr_service.py).
"""

from __future__ import annotations

import io
import itertools
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MAX_BODY_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 80_000_000  # the intake gate's own cap for a picture
# Less than the client's 120 s, so a page nobody waits for any more is dropped from the queue.
ANSWER_SECONDS = 110.0
LINE_KEYS = ("rec_texts", "rec_scores", "rec_boxes", "rec_polys")


class Unreadable(Exception):
    """This page cannot be read; the reader itself is fine."""


class Unavailable(Exception):
    """The reader cannot work now."""


def log(event: str, **fields: object) -> None:
    """One JSON line. Callers pass names, codes and numbers only, never content (I-1)."""
    sys.stdout.write(json.dumps({"event": event, **fields}) + "\n")
    sys.stdout.flush()


class Reader:
    """One model on one thread, with a bounded queue in front of it."""

    def __init__(
        self,
        name: str,
        build: Callable[[], Callable[[Any], dict]],
        check: Callable[[Callable[[Any], dict]], None],
        queue: int,
        on_broken: Callable[[], None] | None = None,
    ) -> None:
        self.name = name
        self.broken = False
        self._check = check
        self._on_broken = on_broken  # None: the failure is outside, and may pass
        self._room = threading.BoundedSemaphore(queue + 1)
        self._thread = ThreadPoolExecutor(1, thread_name_prefix=name)
        self._predict = self._thread.submit(build).result()

    def read(self, picture: Any) -> dict:
        if self.broken or not self._room.acquire(blocking=False):
            raise Unavailable("broken" if self.broken else "busy")
        try:
            page = self._thread.submit(self._work, picture)
        except BaseException:
            self._room.release()
            raise
        page.add_done_callback(lambda _: self._room.release())
        return self._wait(page)

    def _wait(self, page: Future[dict]) -> dict:
        try:
            return page.result(timeout=ANSWER_SECONDS)
        except FutureTimeout:
            page.cancel()  # not started yet: it never will be
            raise Unavailable("timeout") from None

    def _work(self, picture: Any) -> dict:
        try:
            return self._predict(picture)
        except Unavailable:
            raise  # a second reader that is down: this page has to wait for it
        except MemoryError:
            # Out of GPU or host memory is the service's state, not this page's fault: the same
            # page reads once memory is free. As a 422 it refused good documents as unreadable.
            log("reader_out_of_memory", reader=self.name)
            raise Unavailable("memory") from None
        except Exception as error:  # noqa: BLE001 - converted below; Paddle raises RuntimeError for anything
            kind = type(error).__name__
        try:
            self._check(self._predict)
        except Exception as error:  # noqa: BLE001 - any failure of the check means "down"
            log("reader_down", reader=self.name, error=type(error).__name__)
            if self._on_broken is not None:
                self.broken = True
                self._on_broken()
            raise Unavailable("model") from None
        raise Unreadable(kind)


def decode(body: bytes) -> Any:
    """The picture as Paddle takes it: 8-bit BGR, turned upright by its EXIF tag."""
    import numpy as np
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(body), formats=("PNG", "JPEG")) as image:
            if image.width * image.height > MAX_PIXELS:
                raise Unreadable("too_many_pixels")
            upright = ImageOps.exif_transpose(image)
            if "A" in upright.getbands() or "transparency" in upright.info:
                # Clear pixels are paper, not the black that dropping the alpha would leave.
                upright = upright.convert("RGBA")
                paper = Image.new("RGBA", upright.size, "white")
                upright = Image.alpha_composite(paper, upright)
            return np.ascontiguousarray(np.asarray(upright.convert("RGB"))[:, :, ::-1])
    except Unreadable:
        raise
    except Exception as error:  # noqa: BLE001 - Pillow raises OSError, SyntaxError, ValueError...
        raise Unreadable(type(error).__name__) from None


def _plain(value: Any) -> Any:
    """numpy arrays and scalars as JSON takes them."""
    if hasattr(value, "tolist"):
        return value.tolist()
    raise TypeError(type(value).__name__)


def make_handler(readers: dict[str, Reader], decode: Callable[[bytes], Any] = decode) -> type:
    """The request handler over `readers`, keyed by path."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 60  # a silent connection is closed

        def log_message(self, format: str, *args: object) -> None:
            """The base class logs request lines; this service logs its own events."""

        def do_GET(self) -> None:
            if self.path != "/healthz":
                return self._answer(404, {"error": "not_found"})
            state = {path.strip("/"): not reader.broken for path, reader in readers.items()}
            return self._answer(200 if all(state.values()) else 503, state)

        def do_POST(self) -> None:
            started = time.monotonic()
            status, answer, error = self._read()
            self._answer(status, answer)
            seconds = round(time.monotonic() - started, 3)
            path = self.path if self.path in readers else "other"
            log("page", path=path, status=status, seconds=seconds, error=error)

        def _read(self) -> tuple[int, dict, str]:  # noqa: PLR0911 - one return per status
            reader = readers.get(self.path)
            length = self.headers.get("Content-Length", "")
            self.close_connection = True  # until the body has been read whole
            if reader is None:
                return 404, {"error": "not_found"}, "not_found"
            if not (length.isascii() and length.isdigit()):
                return 411, {"error": "length_required"}, "length_required"
            if len(length) > 12 or int(length) > MAX_BODY_BYTES:
                return 413, {"error": "too_large"}, "too_large"
            body = self.rfile.read(int(length))
            if len(body) != int(length):
                return 400, {"error": "cut_short"}, "cut_short"
            self.close_connection = False
            try:
                return 200, reader.read(decode(body)), ""
            except Unreadable as error:
                return 422, {"error": "unreadable"}, str(error)
            except Unavailable as error:
                return 503, {"error": "unavailable"}, str(error)

        def _answer(self, status: int, body: dict) -> None:
            data = json.dumps(body, default=_plain, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                if self.close_connection:
                    self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
            except OSError:  # the caller has gone
                self.close_connection = True
                log("caller_gone")

    return Handler


# ------------------------------------------------------------------- reading a page whole

PICTURE_LABELS = frozenset({"image", "header_image", "footer_image", "seal"})
RETRY_PENALTIES = (1.1, 1.2)  # what breaks a run; 1.0 is the model's own setting
_RUN_TAIL = 240  # characters at the end of a region that must go round one short cycle
_RUN_PERIOD = 40
_RUN_COUNT = 50  # numbers in a row, each one more than the last
_MIN_FORMULAS = 3
_FORMULA_SHARE = 0.25
_MIN_LETTERS = 3  # a logo reads as "O"
_MARKUP = re.compile(r"\$\$.*?\$\$|\$[^$]*\$|\\\[.*?\\\]|\\\(.*?\\\)", re.S)


# A page's first reading is an answer. Another is started only this early, so that it does not
# hold the thread, and the caller, past `ANSWER_SECONDS`.
_EXTRA_SECONDS = ANSWER_SECONDS / 3
_MIN_UNITS = 8


def ran_on(text: str) -> bool:
    """Whether the reader lost its place and repeated itself, or counted, until it was cut off.
    A column of equal amounts or of serial numbers, a line for each, is what the page says."""
    text = text.strip()
    if len(text) < _RUN_TAIL + _RUN_PERIOD:
        return False
    tail = text[-_RUN_TAIL:]
    for period in range(1, _RUN_PERIOD + 1):
        if tail[period:] == tail[:-period]:
            cycle = tail[:period]  # dot leaders are not a run
            return any(ch.isalpha() if "\n" in cycle else ch.isalnum() for ch in cycle)
    last_line = text.splitlines()[-1].split()
    last = last_line[-_RUN_COUNT - 1 : -1]  # without the last, which may be cut short
    if len(last) < _RUN_COUNT or not all(word.isascii() and word.isdigit() for word in last):
        return False
    numbers = [int(word) for word in last]
    return all(after == before + 1 for before, after in itertools.pairwise(numbers))


def _head(text: str) -> int:
    """How long `text` is before the cycle it ends in (0 when it counted instead)."""
    text = text.strip()
    for period in range(1, _RUN_PERIOD + 1):
        if text[-_RUN_TAIL + period :] == text[-_RUN_TAIL:-period]:
            at = len(text) - period
            while at > 0 and text[at - 1] == text[at - 1 + period]:
                at -= 1
            return at
    return 0


def _repeats(page: dict) -> bool:
    """Whether most sentences of a reading are there more than once."""
    text = "\n".join(region["block_content"] for region in _regions(page))
    units = [unit for part in re.split(r"[\n.\u0964]", text) if (unit := part.strip())]
    return len(units) >= _MIN_UNITS and 2 * len(set(units)) < len(units)


def _regions(page: dict) -> list[dict]:
    return page["parsing_res_list"]


def _is_formula(region: dict) -> bool:
    return "formula" in region["block_label"]


def _letters(page: dict) -> int:
    """The letters and digits read as plain text: no formulas, and nothing that ran on."""
    return sum(
        ch.isalnum()
        for region in _regions(page)
        if not _is_formula(region) and not ran_on(region["block_content"])
        for ch in _MARKUP.sub("", region["block_content"])
    )


def _layout_failed(page: dict) -> bool:
    """Whether the layout model made nothing of the page, as it does with some handwriting:
    it finds no text, or takes the words for formulas. A page with a table keeps its layout."""
    read = [region for region in _regions(page) if region["block_content"].strip()]
    if any(region["block_label"] == "table" for region in read):
        return False
    formulas = [len(region["block_content"]) for region in read if _is_formula(region)]
    if len(formulas) >= _MIN_FORMULAS:
        return sum(formulas) >= _FORMULA_SHARE * sum(len(r["block_content"]) for r in read)
    return all(region["block_label"] in PICTURE_LABELS for region in read)


def _extra(model: Callable[..., dict], picture: Any, started: float, **options: Any) -> dict | None:
    """One more reading of a page that has one, or None: too late to start, or it failed. The
    first reading stands then. Out of memory, or a second reader that is down, is the service's
    state and goes up."""
    if time.monotonic() - started > _EXTRA_SECONDS:
        log("no_time_for_another_reading")
        return None
    try:
        return model(picture, **options)
    except (MemoryError, Unavailable):
        raise
    except Exception as error:  # noqa: BLE001 - logged; the page already has a reading to return
        log("another_reading_failed", error=type(error).__name__)
        return None


def _unstick(model: Callable[..., dict], picture: Any, page: dict, started: float) -> dict:
    """Replace each region that ran on by its reading in a retry, when that one did not and
    holds more than the region did before its run."""
    for penalty in RETRY_PENALTIES:
        stuck = [i for i, r in enumerate(_regions(page)) if ran_on(r["block_content"])]
        if not stuck:
            break
        log("ran_on", regions=len(stuck))
        options = {"use_ocr_for_image_block": True, "repetition_penalty": penalty}
        retry = _extra(model, picture, started, **options)
        if retry is None:
            break
        again = _regions(retry)
        for i in stuck:
            region = _regions(page)[i]
            same = len(again) == len(_regions(page)) and (
                again[i]["block_bbox"] == region["block_bbox"]
            )
            if not same or ran_on(again[i]["block_content"]):
                continue
            if len(again[i]["block_content"].strip()) > _head(region["block_content"]):
                region["block_content"] = again[i]["block_content"]
                page["certainty"] = retry.get("certainty")  # of the text now kept
    return page


def _is_better(whole: dict, page: dict) -> bool:
    """Whether the whole-page reading replaces the layout's. Real formulas are formulas in both
    readings; handwriting taken for formulas is words in the whole-page one."""
    formulas = sum(map(_is_formula, _regions(page)))
    seen = sum(len(_MARKUP.findall(region["block_content"])) for region in _regions(whole))
    if (formulas and 2 * seen >= formulas) or _repeats(whole):
        return False
    return _letters(whole) >= max(_letters(page), _MIN_LETTERS)


def read_page(model: Callable[..., dict], picture: Any) -> dict:
    """One page by the vision model, handwriting included.

    The layout model splits a page into regions and the vision model reads each. Notes written
    by hand are often labelled pictures, so pictures are read too (`use_ocr_for_image_block`);
    the caller decides which of those readings are writing. When the layout failed altogether
    the whole page is read as one region, and the better reading is kept (`_is_better`): on 20
    pages of Hindi handwriting that took the character error from 151 % to about 35 %. What
    still runs on is returned as it is, for the caller's quality gate to refuse.
    """
    started = time.monotonic()
    page = _unstick(model, picture, model(picture, use_ocr_for_image_block=True), started)
    if not _layout_failed(page):
        return page
    whole = _extra(model, picture, started, use_layout_detection=False, prompt_label="ocr")
    if whole is None or not _is_better(whole, page):
        return page
    log("read_whole")
    for region in _regions(whole):
        region["block_label"] = "text"
    return whole


# ------------------------------------------------------------------ how sure the model was

UNSURE_TOKEN = math.log(0.5)  # a token the model gave less than an even chance


class Certainty:
    """Counts the tokens the vision model doubted while it read one page.

    PaddleOCR-VL returns no confidence, and its text looks as sure when it guesses at
    handwriting as when it reads print. vLLM can say how likely each token was, but PaddleOCR
    asks for that nowhere and drops it, so `counted` wraps the client's call. Only two numbers
    are kept, never a token (I-1). One reader reads one page at a time, on one thread, so the
    counts between two `take`s are one reading's.
    """

    def __init__(self) -> None:
        self._tokens = self._unsure = 0

    def counted(self, create: Callable[..., Any]) -> Callable[..., Any]:
        async def ask(client: Any, **options: Any) -> Any:
            answer = await create(client, **options, logprobs=True)
            given = answer.choices[0].logprobs
            for token in (given and given.content) or ():
                self._tokens += 1
                self._unsure += token.logprob < UNSURE_TOKEN
            return answer

        return ask

    def take(self) -> dict[str, int] | None:
        """The counts since the last call, or None when the server gave no probabilities."""
        tokens, unsure = self._tokens, self._unsure
        self._tokens = self._unsure = 0
        return {"tokens": tokens, "unsure": unsure} if tokens else None


# ---------------------------------------------------- a second reader for the scripts of India

INDIC_MODEL = "indic-ocr-0.9b"
TEXT_PROMPT = "OCR:"  # what PaddleOCR asks of a region of text; tables and formulas differ
WEAK_SCRIPTS = frozenset(
    {
        "GUJARATI", "GURMUKHI", "KANNADA", "MALAYALAM", "MEETEI", "OL", "ORIYA", "TAMIL", "TELUGU",
    }
)  # fmt: skip
"""Scripts the vision model reads badly, by the first word of their characters' Unicode names."""
SECOND_IS_BETTER = frozenset({"GURMUKHI", "ORIYA"})
"""Of those, where the second reader is the better one though both see the same script."""
DOUBT = -0.19  # mean token log-probability under which the vision model may be in a wrong script
SHORT = 30  # tokens; a shorter reading is a word or two
MADE_UP = -0.8  # under this the second reader made it up
MADE_UP_SHORT = -0.25
CANNOT_TAKE = frozenset({400, 413, 422})
"""Answers about the region that was sent. Any other error is about the server: a wrong address or
model name (404), or too much work (429), would otherwise turn the second reader off unseen."""


def main_script(text: str) -> str:
    """The script most letters of `text` are in; empty for a text without letters."""
    scripts = Counter(unicodedata.name(ch, "?").split(" ")[0] for ch in text if ch.isalpha())
    return max(scripts, key=scripts.__getitem__) if scripts else ""


class Reading:
    """What the choice between two answers for one region rests on."""

    def __init__(self, answer: Any) -> None:
        choice = answer.choices[0]
        text = choice.message.content or ""
        tokens = (choice.logprobs and choice.logprobs.content) or ()
        self.script = main_script(text)
        self.stuck = choice.finish_reason == "length" or ran_on(text)
        self.tokens = len(tokens)
        self.length = _head(text) if ran_on(text) else len(text.strip())
        self.sure = sum(token.logprob for token in tokens) / len(tokens) if tokens else None

    @property
    def in_doubt(self) -> bool:
        """Whether it is worth asking the second reader."""
        if self.sure is None:
            return False
        return self.sure < DOUBT or self.stuck or self.script in WEAK_SCRIPTS


def second_is_better(first: Reading, second: Reading) -> bool:
    """Which of two readings of one region to keep, the first being `in_doubt`.

    Chosen on 1,173 typed-out regions of real scans in 23 languages and half of the handwriting,
    then measured on 3,670 other regions (docs/lens/ocr-accuracy-handwriting-languages.md). The
    vision model takes a script it does not know for Devanagari or Latin, and doubts it. The
    second reader does the same to handwriting, which it was not trained on: Hindi words come
    back as Gujarati ones, so a reading it is not sure of itself is never kept.
    """
    if second.sure is None or (second.stuck and not first.stuck):
        return False
    if second.sure <= (MADE_UP_SHORT if first.tokens < SHORT else MADE_UP):
        return False
    if 2 * second.length < first.length:
        return False  # a word is no reading of a paragraph, however sure the reader is of it
    if first.script == second.script:
        return second.script in SECOND_IS_BETTER or (first.stuck and not second.stuck)
    if second.script in WEAK_SCRIPTS:
        return True
    return bool(second.script) and first.stuck and not second.stuck


class SecondReader:
    """Has a region of text the vision model is unsure of read again by a model made for the
    scripts of India, and keeps the better reading.

    It wraps the client's call, where the region's picture is at hand, so what PaddleOCR does
    before and after is unchanged. Only counts are kept (I-1). When its server is down the error
    goes on, and the page is tried again later: read without it, the page would be stored wrong
    and nothing would show it.
    """

    def __init__(self, client: Any, model: str = INDIC_MODEL) -> None:
        self._client, self._model = client, model
        self._asked = self._taken = 0
        self.down = False
        """Whether a call failed since this was last reset. PaddleOCR may wrap the error."""

    def helping(self, create: Callable[..., Any]) -> Callable[..., Any]:
        async def ask(client: Any, **options: Any) -> Any:
            first = await create(client, **options)
            prompts = [part.get("text") for part in options["messages"][0]["content"]]
            reading = Reading(first)
            if TEXT_PROMPT not in prompts or not reading.in_doubt:
                return first
            self._asked += 1
            try:
                second = await create(self._client, **{**options, "model": self._model})
            except Exception as error:
                if getattr(error, "status_code", None) not in CANNOT_TAKE:
                    self.down = True
                    raise
                # It answers, so it is this region it cannot take, not an outage.
                log("second_reader_refused", status=error.status_code)
                return first
            if not second_is_better(reading, Reading(second)):
                return first
            self._taken += 1
            return second

        return ask

    def take(self) -> dict[str, int]:
        """How many regions were read again since the last call, and how many of those kept."""
        asked, taken = self._asked, self._taken
        self._asked = self._taken = 0
        return {"asked": asked, "taken": taken}


# ------------------------------------------------------------------------------ the models


def _models() -> str:
    return os.environ.get("OCR_MODELS", "/models")


def _onnx() -> bool:
    engine = os.environ.get("OCR_ENGINE", "paddle")
    if engine not in ("paddle", "onnxruntime"):
        raise ValueError("OCR_ENGINE is paddle or onnxruntime")
    return engine == "onnxruntime"


def _line_models() -> tuple[str, str]:
    """Text detection and recognition. The server models take ONNX Runtime 11 to 49 s a page on
    a CPU. The small ones take 1.2 s, and the English one keeps the spaces the server model loses
    on a poor scan (0.5 % of characters wrong, not 10.9 %); neither reads an Indic script."""
    if _onnx():
        return "PP-OCRv5_mobile_det", "en_PP-OCRv5_mobile_rec"
    return "PP-OCRv5_server_det", "PP-OCRv5_server_rec"


def _weights(name: str) -> str:
    """The folder of one model. PaddlePaddle publishes the ONNX form of each under its own name."""
    return f"{_models()}/{name}_onnx" if _onnx() else f"{_models()}/{name}"


def _device() -> dict[str, object]:
    device = os.environ.get("OCR_DEVICE", "cpu")
    if _onnx():
        # The memory arena keeps the largest page's buffers for good; without it memory is flat.
        # Severity 3 is errors only: loading a model warns once for every unused constant in it.
        options: dict[str, object] = {"enable_cpu_mem_arena": False, "log_severity_level": 3}
        if device == "cpu":
            options["intra_op_num_threads"] = int(os.environ.get("OCR_CPU_THREADS", "8"))
        return {"device": device, "engine": "onnxruntime", "engine_config": options}
    if device == "cpu":
        return {"device": device, "cpu_threads": int(os.environ.get("OCR_CPU_THREADS", "8"))}
    return {"device": device}


def build_lite() -> Callable[[Any], dict]:
    from paddleocr import PaddleOCR

    det, rec = _line_models()
    model = PaddleOCR(
        text_detection_model_name=det,
        text_detection_model_dir=_weights(det),
        text_recognition_model_name=rec,
        text_recognition_model_dir=_weights(rec),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        **_device(),
    )

    def predict(picture: Any) -> dict:
        result = next(iter(model.predict(picture))).json["res"]
        height, width = picture.shape[:2]
        return {key: result.get(key) for key in LINE_KEYS} | {"width": width, "height": height}

    return predict


def check_lite(predict: Callable[[Any], dict]) -> None:
    """A page with a black bar on it: the detector has to run, whatever it makes of it."""
    import numpy as np

    page = np.full((200, 400, 3), 255, dtype=np.uint8)
    page[80:120, 50:350] = 0
    predict(page)


def build_vlm() -> Callable[[Any], dict]:
    from openai import AsyncOpenAI
    from openai.resources.chat.completions import AsyncCompletions
    from paddleocr import PaddleOCRVL

    certainty, helper, create = Certainty(), None, AsyncCompletions.create
    if indic := os.environ.get("OCR_INDIC_URL"):
        helper = SecondReader(AsyncOpenAI(base_url=indic, api_key="null").chat.completions)
        create = helper.helping(create)
    AsyncCompletions.create = certainty.counted(create)
    layout = "PP-DocLayoutV4"
    model = PaddleOCRVL(
        layout_detection_model_name=layout,
        layout_detection_model_dir=_weights(layout),
        vl_rec_backend="vllm-server",
        vl_rec_server_url=os.environ["OCR_VLM_URL"],
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        **_device(),
    )

    def once(picture: Any, **options: Any) -> dict:
        certainty.take()  # what a reading that failed half-way left behind
        if helper is None:
            page = next(iter(model.predict(picture, **options))).json["res"]
        else:
            page = _with_helper(helper, lambda: next(iter(model.predict(picture, **options))))
        return {**page, "certainty": certainty.take()}

    return lambda picture: read_page(once, picture)


def _with_helper(helper: SecondReader, read: Callable[[], Any]) -> dict:
    """One reading with the second reader's help. When that is down the page is tried again
    later (503): "unreadable" would have the page left out of its document for good."""
    helper.down = False
    helper.take()
    try:
        page = read().json["res"]
    except Exception:
        if not helper.down:
            raise
        page = None
    if helper.down:
        log("second_reader_down")
        raise Unavailable("second_reader")
    if (counts := helper.take())["asked"]:
        log("second_reader", **counts)
    return page


def check_vlm(predict: Callable[[Any], dict]) -> None:
    """The vision models run in vLLM, and so does the failure that matters: ask vLLM."""
    _ask_health(os.environ["OCR_VLM_URL"])
    if indic := os.environ.get("OCR_INDIC_URL"):
        _ask_health(indic)


def _ask_health(url: str) -> None:
    root = url.rstrip("/").removesuffix("/v1")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"{root}/health", timeout=5) as answer:
        if answer.status != 200:
            raise ConnectionError


def warm_page() -> Any:
    """A page with a few lines of text on it, so the first real page does not pay for the
    models' first run (about half a minute for the vision model, half of a chat deadline)."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("RGB", (1000, 600), "white")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=36)
    for line in range(5):
        draw.text((60, 60 + 90 * line), f"Warm-up line {line + 1}: 0123456789", "black", font)
    return np.ascontiguousarray(np.asarray(page)[:, :, ::-1])


def warm(readers: dict[str, Reader]) -> None:
    """Read one made-up page with each reader. A failure is logged and is not fatal: the
    service answers for itself page by page."""
    page = warm_page()
    for reader in readers.values():
        started = time.monotonic()
        try:
            reader.read(page)
            error = ""
        except (Unreadable, Unavailable) as failure:
            error = str(failure)
        log("warm", reader=reader.name, seconds=round(time.monotonic() - started, 1), error=error)


def _exit_soon() -> None:
    """End the process, once the answers being written have gone out."""
    timer = threading.Timer(2.0, os._exit, (3,))
    timer.daemon = True
    timer.start()


def main() -> None:
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    queue = int(os.environ.get("OCR_QUEUE", "32"))
    started = time.monotonic()
    readers = {
        "/ocr_lite": Reader("ocr_lite", build_lite, check_lite, queue, _exit_soon),
        "/ocr_vlm": Reader("ocr_vlm", build_vlm, check_vlm, queue),
    }
    server = ThreadingHTTPServer(
        ("0.0.0.0", int(os.environ.get("OCR_PORT", "8119"))),  # noqa: S104 - private network
        make_handler(readers),
    )
    server.daemon_threads = True
    warm(readers)
    log("ready", seconds=round(time.monotonic() - started, 1), device=_device()["device"])
    server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
