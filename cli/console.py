"""Utinix work console: every port with a live check, model tests, and a box to ask the model.

    cli/utinix console start        # web page on http://127.0.0.1:13080
    cli/utinix status | test | urls | ask "question"

Runs in the backend venv (for PyYAML). Reads model ports and aliases from the Forge catalogue,
so this file never disagrees with what runs. No user text is logged or stored anywhere: the
server writes no access log, and questions go straight to the model and back (I-1).
Bound to 127.0.0.1: the question box and the model controls have no login, so the page is not
for the office LAN. Model start, stop and switch run deploy/cortex/run-local.sh (the same checks
as the CLI, memory floor included), one action at a time. Every request must name this host
(no DNS rebinding) and every POST must carry the page's per-start token (no cross-site requests).
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import yaml

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "deploy" / "cortex" / "catalogue.yaml"
PAGE = Path(__file__).with_name("console.html")
OFFSET = 10000  # run-local.sh serves catalogue port + 10000 on 127.0.0.1
CONSOLE_PORT = int(os.environ.get("UTINIX_CONSOLE_PORT", "13080"))
CONSOLE_ADDR = os.environ.get("UTINIX_CONSOLE_ADDR", "127.0.0.1")
LAN_IP = os.environ.get("UTINIX_LAN_IP", "192.168.0.127")
FLOOR_GIB = 30
MAX_QUESTION = 4000
PLAYBOOK = (
    "https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/lourdu-raju-e2e-playbook.md"
)
RUN_LOCAL = ROOT / "deploy" / "cortex" / "run-local.sh"
FORGE_STATE = (
    Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".local/state") / "utinix-forge"
)
# A fresh secret per console start. Only a page served by this console knows it, so another
# site open in the same browser cannot start or stop models through it.
TOKEN = secrets.token_urlsafe(32)
CSP = "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"


def out(text: str = "", *, end: str = "\n", err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    stream.write(text + end)
    stream.flush()


def catalogue() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(CATALOGUE.read_text(encoding="utf-8"))
    return data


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
        (
            "Pulse",
            "Grafana (office LAN)",
            "Lourdu + Indra",
            13000,
            "/api/health",
            f"http://{LAN_IP}:13000",
        ),
        ("Pulse", "Prometheus", "Lourdu + Indra", 19090, "/-/ready", f"{local}:19090/alerts"),
        ("Pulse", "Alertmanager", "Lourdu + Indra", 19093, "/-/ready", f"{local}:19093"),
        ("Pulse", "Loki (logs, 180 d)", "Lourdu + Indra", 13100, "/ready", None),
        ("Pulse", "Tempo (traces)", "Lourdu + Indra", 13200, "/ready", None),
        ("Pulse", "OTel collector health", "Lourdu + Indra", 13133, "/", None),
        ("Pulse", "OTLP gRPC in", "Lourdu + Indra", 14317, "tcp", None),
        ("Pulse", "OTLP HTTP in", "Lourdu + Indra", 14318, "tcp", None),
        ("Pulse", "node-exporter", "Lourdu + Indra", 19100, "/metrics", None),
        ("Console", "this console", "Lourdu", CONSOLE_PORT, "/api/ping", f"{local}:{CONSOLE_PORT}"),
    ]
    keys = ("group", "name", "owner", "port", "probe", "url")
    rows: list[dict[str, Any]] = [dict(zip(keys, row, strict=True)) for row in rest]
    for row in rows:
        row["optional"] = "smoke only" in str(row["name"])
    return models + rows


def probe(svc: dict[str, Any]) -> dict[str, Any]:
    start = time.perf_counter()
    try:
        if svc["probe"] == "tcp":
            with socket.create_connection(("127.0.0.1", svc["port"]), timeout=2):
                code = 0
        else:
            req = urllib.request.Request(f"http://127.0.0.1:{svc['port']}{svc['probe']}")
            with urllib.request.urlopen(req, timeout=3) as resp:  # noqa: S310 - fixed local URL
                code = resp.status
        up, detail = True, ("open" if code == 0 else f"HTTP {code}")
    except urllib.error.HTTPError as exc:
        # Loki and Tempo answer 503 for ~15 s after a start while their ingester settles.
        up, detail = False, "starting" if exc.code == 503 else f"HTTP {exc.code}"
    except OSError as exc:
        up, detail = False, "refused" if isinstance(exc, ConnectionRefusedError) else "no answer"
        if isinstance(exc, urllib.error.URLError) and isinstance(
            exc.reason, ConnectionRefusedError
        ):
            detail = "refused"
    ms = round((time.perf_counter() - start) * 1000, 1)
    return {**svc, "up": up, "detail": detail, "ms": ms}


def memory() -> dict[str, float]:
    info = dict(
        line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line
    )

    def gib(key: str) -> float:
        return round(int(info[key].split()[0]) / 1048576, 1)

    return {
        "available_gib": gib("MemAvailable"),
        "total_gib": gib("MemTotal"),
        "floor_gib": FLOOR_GIB,
    }


def status() -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=16) as pool:
        rows = list(pool.map(probe, services()))
    return {"services": rows, "memory": memory(), "checked": time.strftime("%H:%M:%S")}


def _pid_alive(name: str) -> bool:
    """True if run-local.sh's pid file for NAME points at a live vLLM process (pids are reused)."""
    try:
        pid = int((FORGE_STATE / f"{name}.pid").read_text().strip())
        return b"vllm" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except (OSError, ValueError):
        return False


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
        if cat["servers"][alias["server"]].get("kind") == "chat"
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
        checks.append({"check": name, "ok": ok, "detail": detail, "ms": ms})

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
        """Only this console's own address: a rebound DNS name pointing here is refused."""
        hosts = {f"{h}:{CONSOLE_PORT}" for h in (CONSOLE_ADDR, "127.0.0.1", "localhost")}
        origin = self.headers.get("Origin")
        return self.headers.get("Host", "") in hosts and (
            origin is None or origin in {f"http://{h}" for h in hosts}
        )

    def _post_ok(self) -> bool:
        token = self.headers.get("X-Console-Token", "")
        return self._host_ok() and hmac.compare_digest(token.encode(), TOKEN.encode())

    def _body(self, limit: int) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length", "0"))
        if length > limit:
            self._json({"error": "too long"}, 413)
            return None
        try:
            data = json.loads(self.rfile.read(length))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            self._json({"error": "send a JSON object"}, 400)
            return None
        return cast(dict[str, Any], data)

    def do_GET(self) -> None:
        if not self._host_ok():
            self._json({"error": "wrong host"}, 403)
            return
        if self.path == "/":
            body = PAGE.read_bytes().replace(b"__CONSOLE_TOKEN__", TOKEN.encode())
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/ping":
            self._json({"ok": True})
        elif self.path == "/api/status":
            self._json(status())
        elif self.path == "/api/aliases":
            self._json(
                {
                    k: {
                        "thinking": bool(v.get("thinking")),
                        "max_tokens": v.get("max_tokens"),
                        "port": v["port"],
                        "candidate": bool(v.get("candidate")),
                    }
                    for k, v in chat_aliases().items()
                }
            )
        elif self.path == "/api/models":
            self._json({"models": models(), "job": JOBS.view(), "memory": memory()})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        if not self._post_ok():
            self._json({"error": "forbidden: use the console page"}, 403)
            return
        if self.path == "/api/selftest":
            self._json(selftest())
            return
        if self.path == "/api/models":
            self._model_action()
            return
        if self.path != "/api/ask":
            self._json({"error": "not found"}, 404)
            return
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

    def _model_action(self) -> None:
        req = self._body(500)
        if req is None:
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
