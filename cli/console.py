"""Utinix work console: every port with a live check, model tests, and a box to ask the model.

    cli/utinix console start        # web page on http://127.0.0.1:13080
    cli/utinix status | test | urls | ask "question"

Runs in the backend venv (for PyYAML). Reads model ports and aliases from the Forge catalogue,
so this file never disagrees with what runs. No user text is logged or stored anywhere: the
server writes no access log, and questions go straight to the model and back (I-1).
Bound to 127.0.0.1: the question box and the model controls have no login, so the page is not
for the office LAN. Model start, stop and switch run deploy/cortex/run-local.sh (the same checks
as the CLI, memory floor included), one action at a time. Every request must name this host
(no DNS rebinding) and every POST must come from this console's own pages (no cross-site
requests): the classic page sends its per-start token, the built page sends same-origin JSON.

The page: when cli/console-ui/dist exists (`cli/utinix console build`) it is served at / and
talks to the /api/v2 routes (the contract is cli/console-ui/src/api/types.ts); the older
single-file page stays at /classic. The /api/v2 code lives beside this file: console_layers
and console_docs (what the repo holds), console_ops (what is running), console_jobs (running
`cli/utinix` commands), console_data (counts from the databases).
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import console_docs
import console_jobs
import console_layers
import console_ops
import yaml
from console_ops import (
    CATALOGUE,
    CONSOLE_PORT,
    OFFSET,
    catalogue,
    memory,
)

ROOT = Path(__file__).resolve().parents[1]
PAGE = Path(__file__).with_name("console.html")
# The built page (cli/console-ui). UTINIX_CONSOLE_DIST points at another build, for testing.
UI_DIST = Path(os.environ.get("UTINIX_CONSOLE_DIST") or ROOT / "cli" / "console-ui" / "dist")
DEV_UI_PORT = 5175  # `cli/utinix console dev`: Vite serves the page and proxies /api here
CONSOLE_ADDR = os.environ.get("UTINIX_CONSOLE_ADDR", "127.0.0.1")
MAX_QUESTION = 4000
MAX_FOLLOWERS = 16
NO_CONTROL = {
    "bedrock.console": "the console cannot stop or pause itself; use `cli/utinix console` in a "
    "terminal",
    "weave.api-metrics": "the metrics endpoint is part of the API: start or stop the Chat API",
}
FOLLOW_MAX_S = 3600
PLAYBOOK = (
    "https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/lourdu-raju-e2e-playbook.md"
)
RUN_LOCAL = ROOT / "deploy" / "cortex" / "run-local.sh"
# A fresh secret per console start. Only a page served by this console knows it, so another
# site open in the same browser cannot start or stop models through it.
TOKEN = secrets.token_urlsafe(32)
CSP = "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"
# The built page: its own scripts and styles only, nothing from another site, never framed.
UI_CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
    "form-action 'self'"
)
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json",
}


def out(text: str = "", *, end: str = "\n", err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    stream.write(text + end)
    stream.flush()


def services() -> list[dict[str, Any]]:
    """Everything that listens, in the order a person reads it. probe: http path or tcp."""
    cat = catalogue()
    models = [
        {
            "group": "Forge candidates (start by name)"
            if spec.get("candidate")
            else "Forge models",
            "name": f"{name} ({spec['model'].split('/')[-1]})",
            "owner": "Lourdu (Forge)",
            "port": spec["port"] + OFFSET,
            "probe": "/health",
            "url": None,
            "optional": bool(spec.get("candidate")),
        }
        for name, spec in sorted(
            cat["servers"].items(), key=lambda kv: bool(kv[1].get("candidate"))
        )
    ]
    local = "http://127.0.0.1"
    rest = [
        ("API", "utinix-api", "everyone", 8000, "/api/v1/healthz", f"{local}:8000/api/v1/healthz"),
        ("API", "API metrics", "Lourdu (Pulse)", 19464, "/metrics", None),
        ("API", "bench metrics (smoke only)", "Lourdu (Pulse)", 19465, "/metrics", None),
        *(
            ("Pulse", name, "Lourdu + Indra", port, check, url)
            for _, name, _, port, check, url in console_ops.PULSE
        ),
        ("Console", "this console", "Lourdu", CONSOLE_PORT, "/api/ping", f"{local}:{CONSOLE_PORT}"),
    ]
    keys = ("group", "name", "owner", "port", "probe", "url")
    rows: list[dict[str, Any]] = [dict(zip(keys, row, strict=True)) for row in rest]
    for row in rows:
        row["optional"] = "smoke only" in str(row["name"])
    return models + rows


def probe(svc: dict[str, Any]) -> dict[str, Any]:
    timeout = 2 if svc["probe"] == "tcp" else 3
    up, detail, ms = console_ops.check(svc["port"], svc["probe"], timeout)
    return {**svc, "up": up, "detail": detail, "ms": ms}


def status() -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=16) as pool:
        rows = list(pool.map(probe, services()))
    return {"services": rows, "memory": memory(), "checked": time.strftime("%H:%M:%S")}


def _pid_alive(name: str) -> bool:
    """True if run-local.sh's pid file for NAME points at a live vLLM process (pids are reused)."""
    return console_ops.model_pid(name) is not None


def models() -> list[dict[str, Any]]:
    """Every Forge server with its state: running, starting (process up, not healthy), stopped."""
    servers = catalogue()["servers"]
    rows = [
        {
            "group": "",
            "name": name,
            "model": spec["model"].split("/")[-1],
            "kind": spec.get("kind"),
            "candidate": bool(spec.get("candidate")),
            "memory_limit_gib": spec["memory_limit_gib"],
            "port": spec["port"] + OFFSET,
            "probe": "/health",
        }
        for name, spec in servers.items()
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        checked = list(pool.map(probe, rows))
    for row in checked:
        row["state"] = (
            "running" if row["up"] else "starting" if _pid_alive(row["name"]) else "stopped"
        )
        for key in ("group", "probe", "detail", "up"):
            row.pop(key)
        # ModelRow of cli/console-ui/src/api/types.ts, beside what the classic page reads.
        row["role"] = row["kind"]
        row["running"] = row["state"] != "stopped"
        row["healthy"] = row["state"] == "running"
        row["memory_gib"] = row["memory_limit_gib"]
    return checked


class ModelJobs:
    """Start, stop or switch a model through run-local.sh, one action at a time.

    One at a time because vLLM measures free memory while it loads: two loads at once race,
    and the memory-floor check in run-local.sh would see stale numbers.
    """

    MAX_LINES = 40

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.job: dict[str, Any] | None = None

    def view(self) -> dict[str, Any] | None:
        with self._lock:
            return None if self.job is None else {**self.job, "lines": list(self.job["lines"])}

    def submit(self, action: str, name: str) -> dict[str, Any]:
        """Raise ValueError for a bad request, RuntimeError while another action runs."""
        servers = catalogue()["servers"]
        if name not in servers:
            raise ValueError(f"unknown server {name!r}")
        if action == "start":
            steps = [["start", name]]
        elif action == "stop":
            steps = [["stop", name]]
        elif action == "switch":
            if not servers[name].get("candidate"):
                raise ValueError("switch is for candidates; use start for production servers")
            others = [n for n, s in servers.items() if s.get("candidate") and n != name]
            steps = [["stop", *others], ["start", name]]
        else:
            raise ValueError(f"unknown action {action!r}")
        with self._lock:
            if self.job is not None and self.job["state"] == "running":
                raise RuntimeError(f"busy: {self.job['action']} {self.job['name']}")
            self.job = {
                "action": action,
                "name": name,
                "state": "running",
                "started": time.time(),
                "seconds": 0,
                "lines": [],
            }
        threading.Thread(target=self._run, args=(steps,), daemon=True).start()
        return self.view() or {}

    def _say(self, line: str) -> None:
        with self._lock:
            if self.job is not None:
                self.job["lines"] = [*self.job["lines"], line][-self.MAX_LINES :]

    def _run(self, steps: list[list[str]]) -> None:
        ok = True
        for argv in steps:
            # Fixed script, arguments checked against the catalogue above; no shell.
            proc = subprocess.Popen(  # noqa: S603 - argv is the repo script plus catalogue names
                [str(RUN_LOCAL), *argv],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
            )
            for line in proc.stdout or ():
                self._say(line.rstrip())
            if proc.wait() != 0:
                ok = False
                break
        with self._lock:
            if self.job is None:
                return
            self.job["state"] = "done" if ok else "failed"
            self.job["seconds"] = round(time.time() - self.job["started"])


JOBS = ModelJobs()
RUNNER = console_jobs.Runner()


def _classic_busy() -> str | None:
    """A model action started from the classic page, while it runs."""
    job = JOBS.view()
    if job is None or job["state"] != "running":
        return None
    return f"{job['action']} {job['name']} (classic page)"


RUNNER.other_busy = _classic_busy
RUNNER.on_finish.append(lambda _job, _output: console_ops.refresh())
RUNNER.on_finish.append(lambda _job, output: console_docs.record_walls(output))
console_ops.pending_actions = RUNNER.pending


def overview() -> dict[str, Any]:
    """GET /api/v2/overview. Polled every 5 s: probes run in parallel, the rest is cached."""
    rows = console_ops.services()
    return {
        "host": console_ops.host(),
        "git": console_layers.git_info(),
        "layers": console_layers.summaries(rows),
        "services": rows,
    }


def live_feed() -> dict[str, Any]:
    """Is the synthetic feed running, and when did it last write (from its own log)."""
    path = console_ops.log_files().get("synth-live")
    last, ticks = console_ops.synth_feed(console_ops.tail_text(path) if path else "")
    return {
        # The overview's own answer for the service: "up" there is "running" here, always.
        "running": console_ops.state_of("bedrock.synth-live") == "up",
        "last_tick": last,
        "ticks": ticks,
    }


def chat_aliases() -> dict[str, dict[str, Any]]:
    """Cortex chat aliases, plus each candidate server under its own name (plain settings)."""
    cat = catalogue()
    targets = {
        name: {
            **alias,
            "served": alias["server"],
            "port": cat["servers"][alias["server"]]["port"] + OFFSET,
        }
        for name, alias in cat["aliases"].items()
        # External models (ADR 0030) run nowhere on the box, so they have no port to try here.
        if cat["servers"].get(alias["server"], {}).get("kind") == "chat"
    }
    for name, spec in cat["servers"].items():
        if spec.get("candidate") and spec.get("kind") == "chat":
            targets[name] = {
                "server": name,
                "served": name,
                "port": spec["port"] + OFFSET,
                "thinking": False,
                "max_tokens": 1024,
                "temperature": 0.1,
                "total_timeout_s": 120,
                "candidate": True,
            }
    return targets


def _post(port: int, path: str, body: dict[str, Any], timeout: float) -> Any:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - fixed local URL


def ask(alias: str, question: str) -> Iterator[dict[str, Any]]:
    """Stream an answer as events: token / done / error. Hidden thinking is never returned."""
    aliases = chat_aliases()
    if alias not in aliases:
        yield {"t": "error", "v": f"unknown alias {alias!r}; use one of {', '.join(aliases)}"}
        return
    question = question.strip()
    if not question or len(question) > MAX_QUESTION:
        yield {"t": "error", "v": f"ask 1 to {MAX_QUESTION} characters"}
        return
    cfg = aliases[alias]
    body: dict[str, Any] = {
        "model": cfg["served"],
        "messages": [{"role": "user", "content": question}],
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": bool(cfg.get("thinking"))},
        "max_tokens": cfg.get("max_tokens", 1024),
    }
    if cfg.get("thinking") and cfg.get("thinking_budget"):
        body["thinking_token_budget"] = cfg["thinking_budget"]
    if cfg.get("temperature") is not None:
        body["temperature"] = cfg["temperature"]
    start = time.perf_counter()
    first: float | None = None
    tokens = 0
    finish = "unknown"
    try:
        with _post(
            cfg["port"], "/v1/chat/completions", body, cfg.get("total_timeout_s", 300)
        ) as resp:
            for raw in resp:
                line = raw.decode().strip()
                if not line.startswith("data:") or line == "data: [DONE]":
                    continue
                chunk = json.loads(line[5:])
                if chunk.get("usage"):
                    tokens = chunk["usage"].get("completion_tokens", tokens)
                for choice in chunk.get("choices", []):
                    text = choice.get("delta", {}).get("content")
                    if text:
                        first = first or time.perf_counter()
                        yield {"t": "token", "v": text}
                    finish = choice.get("finish_reason") or finish
    except (OSError, ValueError) as exc:
        yield {
            "t": "error",
            "v": f"{alias}: {type(exc).__name__} (is the model up? utinix models status)",
        }
        return
    total = time.perf_counter() - start
    yield {
        "t": "done",
        "alias": alias,
        "first_word_ms": round((first - start) * 1000) if first else None,
        "total_ms": round(total * 1000),
        "tokens": tokens,
        "tok_per_s": round(tokens / total, 1) if total else None,
        "finish": finish,
    }


def selftest() -> list[dict[str, Any]]:
    """Fixed, non-personal inputs through every model, via the real Cortex client for embed and
    rerank (it adds the reranker's prompt format). Same idea as forge-smoke, in seconds."""
    for name, spec in catalogue()["servers"].items():
        os.environ.setdefault(
            f"UTINIX_CORTEX_URL_{name.upper().replace('-', '_')}",
            f"http://127.0.0.1:{spec['port'] + OFFSET}",
        )
    from utinix.cortex.catalogue import load_catalogue  # noqa: PLC0415 - after the env is set
    from utinix.cortex.client import VLLMCortex  # noqa: PLC0415
    from utinix.cortex.errors import CortexError  # noqa: PLC0415

    docs = [
        "The canteen opens at 9 in the morning.",
        "Section 4.2: tampering with a domestic meter attracts a penalty.",
        "Bills are due within 15 days of issue.",
    ]
    checks: list[dict[str, Any]] = []

    def record(name: str, start: float, ok: bool, detail: str) -> None:
        ms = round((time.perf_counter() - start) * 1000, 1)
        checks.append({"check": name, "name": name, "ok": ok, "detail": detail, "ms": ms})

    async def via_cortex() -> None:
        cortex = VLLMCortex(load_catalogue(CATALOGUE))
        try:
            start = time.perf_counter()
            try:
                vec = (await cortex.embed(["meter tampering penalty"], kind="query"))[0]
                record("embed", start, True, f"{len(vec)} dims")
            except CortexError as exc:
                record("embed", start, False, type(exc).__name__)
            start = time.perf_counter()
            try:
                top = (await cortex.rerank("penalty for meter tampering", docs, top_n=1))[0]
                right = "tampering" in docs[top.index]
                record(
                    "rerank",
                    start,
                    right,
                    f"top: {docs[top.index][:32]!r} score {top.score:.3f}"
                    + ("" if right else " (WRONG passage)"),
                )
            except CortexError as exc:
                record("rerank", start, False, type(exc).__name__)
        finally:
            await cortex.aclose()

    asyncio.run(via_cortex())
    start = time.perf_counter()
    events = list(ask("swift", "Reply with the single word: ready"))
    done = next((e for e in events if e["t"] in ("done", "error")), {"t": "error", "v": "no reply"})
    if done["t"] == "error":
        record("answer (swift)", start, False, str(done["v"]))
    else:
        words = "".join(e["v"] for e in events if e["t"] == "token").strip()
        record(
            "answer (swift)",
            start,
            bool(words),
            f"{words[:20]!r} first word {done['first_word_ms']} ms",
        )
    return checks


BENCH_PROMPT = (
    "A consumer writes: my electricity bill doubled this month although my usage was normal. "
    "Explain to a customer-care agent, step by step, what to check: the meter reading, the "
    "tariff slab, arrears, estimated billing and possible meter faults."
)


def _timed_stream(
    target: dict[str, Any], prompt: str, max_tokens: int, fixed: bool
) -> dict[str, Any]:
    """One streamed request. fixed=True forces exactly max_tokens (ignore_eos), for fair speed."""
    body: dict[str, Any] = {
        "model": target["served"],
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": False},
        "max_tokens": max_tokens,
        "temperature": 0.0,
    }
    if fixed:
        body["ignore_eos"] = True
    start = time.perf_counter()
    first: float | None = None
    tokens, text = 0, list[str]()
    with _post(target["port"], "/v1/chat/completions", body, 300) as resp:
        for raw in resp:
            line = raw.decode().strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            chunk = json.loads(line[5:])
            if chunk.get("usage"):
                tokens = chunk["usage"].get("completion_tokens", tokens)
            for choice in chunk.get("choices", []):
                piece = choice.get("delta", {}).get("content")
                if piece:
                    first = first or time.perf_counter()
                    text.append(piece)
    end = time.perf_counter()
    first = first or end
    decode_s = end - first
    return {
        "ttft_ms": (first - start) * 1000,
        "tokens": tokens,
        "tok_s": (tokens - 1) / decode_s if tokens > 1 and decode_s > 0 else 0.0,
        "wall_s": end - start,
        "text": "".join(text),
    }


def _pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def bench(name: str, users: list[int], max_tokens: int = 256) -> list[dict[str, Any]]:
    """Same prompt, same answer length, N users at once: first word, per-user and total tok/s."""
    target = chat_aliases()[name]
    _timed_stream(target, BENCH_PROMPT, 16, fixed=True)  # warm-up: graphs and caches
    rows: list[dict[str, Any]] = []

    def one(_: int) -> dict[str, Any]:
        return _timed_stream(target, BENCH_PROMPT, max_tokens, True)

    for n in users:
        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=n) as pool:
            runs = list(pool.map(one, range(n)))
        wall = time.perf_counter() - start
        ttft = [r["ttft_ms"] for r in runs]
        rows.append(
            {
                "users": n,
                "ttft_p50_ms": round(_pct(ttft, 0.5)),
                "ttft_p95_ms": round(_pct(ttft, 0.95)),
                "per_user_tok_s": round(_pct([r["tok_s"] for r in runs], 0.5), 1),
                "total_tok_s": round(sum(r["tokens"] for r in runs) / wall, 1),
            }
        )
    return rows


COMPARE = [
    (
        "classify",
        "Classify this message into exactly one of: billing, outage, new_connection, "
        "meter_fault, other. Reply with the label only.\nMessage: There is no power in our street "
        "since 6 am.",
    ),
    (
        "rewrite",
        "Rewrite as a short search query, nothing else: what is the penalty if someone "
        "tampers with a domestic electricity meter under the supply code",
    ),
    ("hindi", "बिजली का बिल अचानक ज़्यादा आने के तीन सामान्य कारण एक-एक पंक्ति में बताइए।"),
    ("explain", "In two sentences, explain power factor to a new utility clerk."),
]


FOLLOWERS = threading.BoundedSemaphore(MAX_FOLLOWERS)


def _aliases_view() -> dict[str, dict[str, Any]]:
    return {
        k: {
            "thinking": bool(v.get("thinking")),
            "max_tokens": v.get("max_tokens"),
            "port": v["port"],
            "candidate": bool(v.get("candidate")),
        }
        for k, v in chat_aliases().items()
    }


def static_target(dist: Path, path: str) -> Path | None:
    """The file to serve for a page path: a real file under `dist`, or index.html for a route
    the page handles itself. None when there is no build, the path leaves `dist`, or it names
    a file that is not there (a missing script must be a 404, not a page of HTML)."""
    index = dist / "index.html"
    if not index.is_file():
        return None
    rel = path.lstrip("/")
    if not rel:
        return index
    base = dist.resolve()
    try:
        target = (base / rel).resolve()
    except (OSError, ValueError):
        return None
    if not target.is_relative_to(base):
        return None
    if target.is_file():
        return target
    return None if Path(rel).suffix or rel.startswith("assets/") else index


class Handler(BaseHTTPRequestHandler):
    server_version = "utinix-console"

    def log_message(self, format: str, *args: Any) -> None:
        """No access log: nothing about a request is written anywhere (I-1)."""

    def _json(self, data: Any, code: int = 200) -> None:
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self) -> bool:
        """Only this console's own address: a rebound DNS name pointing here is refused.
        The page's dev server (`console dev`, loopback only) proxies here under its own name."""
        hosts = {f"{h}:{CONSOLE_PORT}" for h in (CONSOLE_ADDR, "127.0.0.1", "localhost")}
        hosts |= {f"{h}:{DEV_UI_PORT}" for h in ("127.0.0.1", "localhost")}
        origin = self.headers.get("Origin")
        return self.headers.get("Host", "") in hosts and (
            origin is None or origin in {f"http://{h}" for h in hosts}
        )

    def _post_ok(self) -> bool:
        """A POST must come from one of this console's own pages.

        The classic page proves it with the per-start token. The built page is static files and
        has no token: its POSTs are JSON, which a page on another site cannot send here without
        a CORS preflight this server never answers, and the browser's own Sec-Fetch-Site header
        must say same-origin when it is there (curl and scripts on this machine do not send it).
        """
        if not self._host_ok():
            return False
        token = self.headers.get("X-Console-Token", "")
        if hmac.compare_digest(token.encode(), TOKEN.encode()):
            return True
        kind = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        site = self.headers.get("Sec-Fetch-Site", "same-origin")
        return kind == "application/json" and site == "same-origin"

    def _body(self, limit: int, *, empty_ok: bool = False) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length") or "0")
        if length > limit:
            self._json({"error": "too long"}, 413)
            return None
        if length == 0 and empty_ok:
            return {}
        try:
            data = json.loads(self.rfile.read(length))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            self._json({"error": "send a JSON object"}, 400)
            return None
        return cast(dict[str, Any], data)

    # ------------------------------------------------------------------ GET
    def do_GET(self) -> None:
        if not self._host_ok():
            self._json({"error": "wrong host"}, 403)
            return
        url = urllib.parse.urlsplit(self.path)
        if url.path.startswith("/api/"):
            try:
                self._api_get(url.path, urllib.parse.parse_qs(url.query))
            except (OSError, yaml.YAMLError) as exc:
                # A file this route reads is missing or unreadable. Never the message: it can
                # hold a path, and nothing else about the machine belongs in a response.
                self._json({"error": f"could not read the repository: {type(exc).__name__}"}, 500)
        elif url.path == "/classic" or (url.path == "/" and not (UI_DIST / "index.html").is_file()):
            self._classic()
        else:
            self._static(url.path)

    def _api_get(self, path: str, query: dict[str, list[str]]) -> None:
        fixed = {
            "/api/ping": lambda: {"ok": True},
            "/api/status": status,
            "/api/aliases": _aliases_view,
            "/api/v2/overview": overview,
            "/api/v2/specs": console_docs.specs,
            "/api/v2/commands": lambda: [c.spec() for c in console_jobs.COMMANDS],
            "/api/v2/jobs": RUNNER.jobs,
            "/api/v2/logs": console_ops.log_infos,
        }
        if path in fixed:
            self._json(fixed[path]())
            return
        parts = [urllib.parse.unquote(part) for part in path.split("/")[2:]]
        if path == "/api/models":
            self._models()
        elif path == "/api/v2/data":
            import console_data  # noqa: PLC0415 - loads the database driver; only when asked

            self._json(console_data.overview(live_feed))
        elif path == "/api/v2/doc":
            self._found(console_docs.read_doc(query.get("path", [""])[0]), "no such document")
        elif parts[:2] == ["v2", "layers"] and len(parts) == 3:
            detail = console_layers.detail(parts[2], console_ops.services())
            self._found(detail, "no such layer")
        elif parts[:2] == ["v2", "jobs"] and len(parts) == 3:
            self._found(RUNNER.job(parts[2]), "no such job")
        elif parts[:2] == ["v2", "logs"] and len(parts) in (3, 4):
            self._log(parts[2], query, follow=parts[3:] == ["follow"], known=len(parts) == 3)
        else:
            self._json({"error": "not found"}, 404)

    def _found(self, data: dict[str, Any] | None, missing: str) -> None:
        if data is None:
            self._json({"error": missing}, 404)
        else:
            self._json(data)

    def _models(self) -> None:
        """{models, job, memory}, as both pages read it. Each row also has the ModelRow fields
        of the contract (role, running, healthy, memory_gib)."""
        self._json({"models": models(), "job": JOBS.view(), "memory": memory()})

    def _classic(self) -> None:
        body = PAGE.read_bytes().replace(b"__CONSOLE_TOKEN__", TOKEN.encode())
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _static(self, path: str) -> None:
        """The built page: a file under dist/, or index.html for a route the page handles."""
        target = static_target(UI_DIST, urllib.parse.unquote(path))
        if target is None:
            self._json({"error": "not found"}, 404)
            return
        try:
            body = target.read_bytes()
        except OSError:
            self._json({"error": "not found"}, 404)
            return
        kind = CONTENT_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0]
        hashed = target.parent.name == "assets"  # Vite puts a content hash in these names
        self.send_response(200)
        self.send_header("Content-Type", kind or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Cache-Control", "public, max-age=31536000, immutable" if hashed else "no-cache"
        )
        self.send_header("Content-Security-Policy", UI_CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------ streams
    def _stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _send(self, line: str) -> bool:
        """One line of a stream, flushed. False when nobody is reading any more."""
        try:
            self.wfile.write((line + "\n").encode())
            self.wfile.flush()
        except OSError:
            return False
        return True

    def _log(self, name: str, query: dict[str, list[str]], *, follow: bool, known: bool) -> None:
        # The name is looked up in a listing of the two log folders; it is never part of a path.
        path = console_ops.log_files().get(name)
        if path is None or not (follow or known):
            self._json({"error": "no such log"}, 404)
            return
        wanted = query.get("lines", ["0" if follow else "300"])[0]
        lines = int(wanted) if wanted.isdigit() else 300
        if not follow:
            self._json({"name": name, "lines": console_ops.tail(path, lines)})
            return
        if not FOLLOWERS.acquire(blocking=False):
            self._json({"error": "too many logs are being followed"}, 429)
            return
        try:
            self._stream()
            for line in console_ops.tail(path, lines) if lines else []:
                if not self._send(json.dumps({"line": line}, ensure_ascii=False)):
                    return
            deadline = time.monotonic() + FOLLOW_MAX_S
            quiet = 0
            for line in console_ops.follow(path):
                if line is not None:
                    alive = self._send(json.dumps({"line": line}, ensure_ascii=False))
                else:
                    quiet += 1
                    # An empty line every 2 s: the only way to learn that the page has gone.
                    alive = quiet % 4 != 0 or self._send("")
                if not alive or time.monotonic() > deadline:
                    return
        finally:
            FOLLOWERS.release()

    def _run_job(self, args: object) -> None:
        """Start `cli/utinix <args>` and stream its JobEvents until it exits."""
        try:
            job = RUNNER.start(args)
        except console_jobs.CommandError as exc:
            self._json({"error": str(exc)}, 400)
            return
        except console_jobs.BusyError as exc:
            self._json({"error": str(exc)}, 409)
            return
        self._stream()
        while True:
            event = job.events.get()
            if not self._send(json.dumps(event, ensure_ascii=False)):
                RUNNER.stop_listening(job)  # the command goes on; see GET /api/v2/jobs/{id}
                return
            if event["t"] == "exit":
                return

    # ------------------------------------------------------------------ POST
    def do_POST(self) -> None:
        if not self._post_ok():
            self._json({"error": "forbidden: use the console page"}, 403)
            return
        path = urllib.parse.urlsplit(self.path).path
        routes = {
            "/api/selftest": lambda: self._json(selftest()),
            "/api/models": self._model_action,
            "/api/trace": self._trace,
            "/api/ask": self._ask,
            "/api/v2/run": self._run,
        }
        route = routes.get(path)
        if route is not None:
            route()
            return
        parts = [urllib.parse.unquote(part) for part in path.split("/")[2:]]
        if parts[:2] == ["v2", "jobs"] and parts[3:] == ["cancel"]:
            self._json({"ok": RUNNER.cancel(parts[2])})
        elif parts[:2] == ["v2", "services"] and len(parts) == 4:
            self._service_action(parts[2], parts[3])
        else:
            self._json({"error": "not found"}, 404)

    def _run(self) -> None:
        req = self._body(64_000)
        if req is not None:
            self._run_job(req.get("args"))

    def _service_action(self, service_id: str, action: str) -> None:
        if self._body(1000, empty_ok=True) is None:
            return
        row = next((r for r in console_ops.services() if r["id"] == service_id), None)
        name = console_ops.control_name(service_id)
        if row is None:
            self._json({"error": f"no service {service_id!r}"}, 404)
        elif action not in console_ops.ACTIONS:
            self._json({"error": f"unknown action {action!r}"}, 400)
        elif name is None:
            self._json(
                {"error": NO_CONTROL.get(service_id, f"{row['name']} has no controls here")}, 409
            )
        elif action not in row["actions"]:
            possible = ", ".join(row["actions"]) or "nothing"
            self._json(
                {
                    "error": f"cannot {action} {row['name']} while it is {row['state']} "
                    f"(possible now: {possible})"
                },
                409,
            )
        else:
            self._run_job(console_jobs.service_args(action, name))

    def _ask(self) -> None:
        req = self._body(MAX_QUESTION * 4 + 200)
        if req is None:
            return
        if not isinstance(req.get("alias"), str) or not isinstance(req.get("question"), str):
            self._json({"error": "send {alias, question}"}, 400)
            return
        alias, question = req["alias"], req["question"]
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        for event in ask(alias, question):
            self.wfile.write((json.dumps(event) + "\n").encode())
            self.wfile.flush()

    def _trace(self) -> None:
        """Ask with documents: one grounded answer, each layer's step streamed as it happens.

        ``history`` (optional) is the chat so far for a follow-up: user/assistant pairs, oldest
        first, at most 20 turns of 16,000 characters each. The trace masks it (I-6)."""
        req = self._body(MAX_QUESTION * 4 + 200 + 20 * 16_000 * 4)
        if req is None:
            return
        question = req.get("question")
        if not isinstance(question, str) or not 0 < len(question.strip()) <= MAX_QUESTION:
            self._json({"error": f"ask 1 to {MAX_QUESTION} characters"}, 400)
            return
        history = req.get("history", [])
        if not (
            isinstance(history, list)
            and len(history) <= 20
            and len(history) % 2 == 0
            and all(
                isinstance(turn, dict)
                and turn.get("role") == ("user", "assistant")[i % 2]
                and isinstance(turn.get("text"), str)
                and 0 < len(turn["text"]) <= 16_000
                for i, turn in enumerate(history)
            )
        ):
            self._json({"error": "history: up to 20 user/assistant turns, in pairs"}, 400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def emit(event: dict[str, Any]) -> None:
            self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
            self.wfile.flush()

        import chat_trace  # noqa: PLC0415 - needs the dev database; only loaded when asked

        try:
            asyncio.run(chat_trace.trace(question.strip(), emit, history))
        except (OSError, RuntimeError, ValueError) as exc:
            message = f"{type(exc).__name__} (is `cli/utinix chat up` done?)"
            emit({"t": "error", "v": message, "message": message})

    def _model_action(self) -> None:
        req = self._body(500)
        if req is None:
            return
        busy = RUNNER.busy()
        if busy is not None:
            self._json({"error": f"busy: {busy}"}, 409)
            return
        try:
            job = JOBS.submit(str(req.get("action")), str(req.get("name")))
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
            return
        except RuntimeError as exc:
            self._json({"error": str(exc)}, 409)
            return
        self._json(job, 202)


def _required_down(data: dict[str, Any]) -> list[str]:
    return [r["name"] for r in data["services"] if not r["up"] and not r["optional"]]


def _print_status(wait_s: int = 0) -> int:
    data = status()
    deadline = time.monotonic() + wait_s
    while _required_down(data) and time.monotonic() < deadline:
        time.sleep(3)
        data = status()
    group = None
    for row in data["services"]:
        if row["group"] != group:
            group = row["group"]
            out(f"\n{group}")
        mark = "up  " if row["up"] else "DOWN"
        url = f"  {row['url']}" if row["url"] else ""
        out(
            f"  {mark}  {row['port']:>5}  {row['name']:<42} {row['detail']:<9} "
            f"{row['ms']:>6} ms{url}"
        )
    mem = data["memory"]
    floor = "ok" if mem["available_gib"] >= mem["floor_gib"] else "BELOW FLOOR"
    out(
        f"\nmemory available {mem['available_gib']} of {mem['total_gib']} GiB "
        f"(floor {mem['floor_gib']}, {floor})"
    )
    return 1 if _required_down(data) else 0


def _cmd_serve(_: argparse.Namespace) -> int:
    server = ThreadingHTTPServer((CONSOLE_ADDR, CONSOLE_PORT), Handler)
    # Count files and read git once now, so the first overview does not wait for it.
    threading.Thread(target=console_layers.warm, daemon=True).start()
    out(f"utinix console on http://{CONSOLE_ADDR}:{CONSOLE_PORT}")
    server.serve_forever()
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    return _print_status(args.wait)


def _cmd_test(_: argparse.Namespace) -> int:
    code = _print_status()
    out("\nmodel checks")
    for c in selftest():
        out(f"  {'ok  ' if c['ok'] else 'FAIL'}  {c['check']:<16} {c['ms']:>8} ms  {c['detail']}")
        code = code or (0 if c["ok"] else 1)
    return code


def _cmd_bench(args: argparse.Namespace) -> int:
    out(f"{args.target}: {args.tokens} tokens per answer, same prompt, temperature 0")
    out(f"{'users':>6} {'first word p50':>15} {'p95':>8} {'tok/s per user':>15} {'total':>8}")
    for r in bench(args.target, [int(u) for u in args.users.split(",")], args.tokens):
        out(
            f"{r['users']:>6} {r['ttft_p50_ms']:>12} ms {r['ttft_p95_ms']:>5} ms "
            f"{r['per_user_tok_s']:>15} {r['total_tok_s']:>8}"
        )
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    up = {s["port"] for s in status()["services"] if s["up"]}
    targets = chat_aliases()
    names = args.targets or ["swift"] + [n for n, t in targets.items() if t.get("candidate")]
    names = [n for n in names if targets[n]["port"] in up]
    for label, prompt in COMPARE:
        out(f"\n== {label}: {prompt.splitlines()[-1][:90]}")
        for name in names:
            r = _timed_stream(targets[name], prompt, 160, fixed=False)
            answer = " ".join(r["text"].split())[:300]
            out(f"  {name:<13} {r['ttft_ms']:>5.0f} ms  {answer}")
    return 0


def _cmd_urls(_: argparse.Namespace) -> int:
    for row in services():
        if row["url"]:
            out(f"{row['name']:<28} {row['url']}")
    out(f"{'playbook':<28} {PLAYBOOK}")
    return 0


def _cmd_ask(args: argparse.Namespace) -> int:
    for event in ask(args.alias, " ".join(args.question)):
        if event["t"] == "token":
            out(event["v"], end="")
        elif event["t"] == "error":
            out(f"error: {event['v']}", err=True)
            return 1
        else:
            out(
                f"\n\n[{event['alias']}] first word {event['first_word_ms']} ms, "
                f"{event['tokens']} tokens in {event['total_ms']} ms ({event['tok_per_s']} tok/s)"
            )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="console.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    p_status = sub.add_parser("status")
    p_status.add_argument("--wait", type=int, default=0, help="seconds to wait for all to be up")
    sub.add_parser("test")
    sub.add_parser("urls")
    p_bench = sub.add_parser("bench")
    p_bench.add_argument("target", help="alias (reason, swift) or candidate server name")
    p_bench.add_argument("--users", default="1,8,32")
    p_bench.add_argument("--tokens", type=int, default=256)
    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("targets", nargs="*", help="default: swift and every running candidate")
    p_ask = sub.add_parser("ask")
    p_ask.add_argument("-a", "--alias", default="reason")
    p_ask.add_argument("question", nargs="+")
    args = parser.parse_args()

    commands = {
        "serve": _cmd_serve,
        "status": _cmd_status,
        "test": _cmd_test,
        "bench": _cmd_bench,
        "compare": _cmd_compare,
        "urls": _cmd_urls,
        "ask": _cmd_ask,
    }
    return commands[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
