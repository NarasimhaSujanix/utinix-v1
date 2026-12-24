"""Parity of the LiteLLM proxy path against direct vLLM, on the real model (ADR 0027 step 4b, #521).

Light load only: short answers, at most 10 requests at once. Run on Spark A with the proxy up
(`docker compose up -d` in this directory):

    LITELLM_MASTER_KEY=... uv run python ../deploy/litellm/parity_spark.py

The checks:
1. `usage` is passed through: with a schema that allows one output only, text and usage are
   identical direct vs proxy. (Free text differs run to run even at temperature 0 on this model.)
2. Reasoning tokens (#264) arrive through the proxy with thinking on.
3. Strict `json_schema` output parses through the proxy.
4. A client hang-up frees the vLLM slot (`num_requests_running` drops back).
5. The real `VLLMCortex` with `proxy_auth` answers reason, swift and draft through the proxy.
6. An upstream cut mid-stream raises the same Cortex error as a cut on the direct path.
7. TTFT p50 at 10 concurrent, direct vs proxy, against the P0 target (p50 < 3 s).
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

DIRECT = os.environ.get("DIRECT", "http://127.0.0.1:18000")
PROXY = os.environ.get("PROXY", "http://172.30.27.10:4000")
KEY = os.environ["LITELLM_MASTER_KEY"]
AUTH = {"Authorization": f"Bearer {KEY}"}
CATALOGUE = Path(__file__).resolve().parents[1] / "cortex" / "catalogue.yaml"
PROMPT = "Name three parts of an electricity meter, comma separated."


def _body(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": "reason",
        "messages": [{"role": "user", "content": PROMPT}],
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": 48,
        "temperature": 0.0,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    body.update(over)
    return body


async def _stream(
    client: httpx.AsyncClient, base: str, body: dict[str, Any], headers: dict[str, str] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {"text": "", "reasoning": "", "usage": None, "ttft": None, "deltas": 0}
    t0 = time.perf_counter()
    async with client.stream(
        "POST", f"{base}/v1/chat/completions", json=body, headers=headers or {}, timeout=120
    ) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            if not line.startswith("data:") or line.strip() == "data: [DONE]":
                continue
            chunk = json.loads(line[5:])
            for ch in chunk.get("choices") or []:
                d = ch.get("delta") or {}
                if d.get("content"):
                    out["deltas"] += 1
                    if out["ttft"] is None:
                        out["ttft"] = time.perf_counter() - t0
                    out["text"] += d["content"]
                out["reasoning"] += d.get("reasoning_content") or d.get("reasoning") or ""
            if chunk.get("usage"):
                out["usage"] = {k: chunk["usage"][k] for k in ("prompt_tokens", "completion_tokens")}
    return out


def _running() -> float:
    text = httpx.get(f"{DIRECT}/metrics", timeout=5).text
    return sum(
        float(line.rsplit(" ", 1)[1])
        for line in text.splitlines()
        if line.startswith("vllm:num_requests_running")
    )


async def check_text_and_usage(c: httpx.AsyncClient) -> str:
    # A schema that allows exactly one output, so both paths generate the same tokens.
    schema = {"type": "object", "properties": {"a": {"const": "ok"}}, "required": ["a"],
              "additionalProperties": False}
    rf = {"type": "json_schema", "json_schema": {"name": "fixed", "schema": schema, "strict": True}}
    d = await _stream(c, DIRECT, _body(response_format=rf))
    p = await _stream(c, PROXY, _body(response_format=rf), AUTH)
    assert d["text"] == p["text"], (d["text"], p["text"])
    assert d["usage"] == p["usage"], (d["usage"], p["usage"])
    return f"forced output {p['text']!r}: usage identical {p['usage']}"


async def check_reasoning(c: httpx.AsyncClient) -> str:
    over = {"chat_template_kwargs": {"enable_thinking": True}, "thinking_token_budget": 128,
            "max_tokens": 256}
    d = await _stream(c, DIRECT, _body(**over))
    p = await _stream(c, PROXY, _body(**over), AUTH)
    assert d["reasoning"], "direct vLLM sent no reasoning tokens"
    assert p["reasoning"], "the proxy dropped the reasoning tokens"
    return f"reasoning chars direct={len(d['reasoning'])} proxy={len(p['reasoning'])}"


async def check_json_schema(c: httpx.AsyncClient) -> str:
    schema = {"type": "object", "properties": {"parts": {"type": "array", "items": {"type": "string"}}},
              "required": ["parts"], "additionalProperties": False}
    rf = {"type": "json_schema", "json_schema": {"name": "parts", "schema": schema, "strict": True}}
    p = await _stream(c, PROXY, _body(response_format=rf, max_tokens=128), AUTH)
    parsed = json.loads(p["text"])
    assert isinstance(parsed.get("parts"), list), parsed
    return f"valid JSON, {len(parsed['parts'])} parts"


async def check_hangup_frees_slot(c: httpx.AsyncClient) -> str:
    before = _running()
    body = _body(max_tokens=1024, messages=[{"role": "user", "content": "Count from 1 to 400."}])
    async with c.stream("POST", f"{PROXY}/v1/chat/completions", json=body, headers=AUTH,
                        timeout=120) as r:
        n = 0
        async for line in r.aiter_lines():
            n += line.startswith("data:")
            if n >= 5:
                break  # hang up mid-stream
    for _ in range(20):
        await asyncio.sleep(0.5)
        if _running() <= before:
            return f"slot freed after hang-up (running back to {before:.0f})"
    raise AssertionError(f"vLLM still running {_running()} > {before} after hang-up")


async def check_cortex_end_to_end() -> str:
    from utinix.cortex.catalogue import load_catalogue
    from utinix.cortex.client import VLLMCortex
    from utinix.cortex.ports import ChatAlias, Message

    os.environ["UTINIX_CORTEX_URL_REASON"] = PROXY
    cortex = VLLMCortex(load_catalogue(CATALOGUE), proxy_auth=(PROXY, KEY))
    try:
        ready = await cortex.ready()
        assert ready.get("reason"), ready
        out = []
        for alias in (ChatAlias.SWIFT, ChatAlias.REASON, ChatAlias.DRAFT):
            r = await cortex.complete(alias, [Message("user", "Reply with one word: ready")],
                                      max_tokens=2300 if alias is ChatAlias.DRAFT else 16)
            assert r.text.strip(), alias
            out.append(f"{alias.value}={r.usage.completion_tokens}tok")
        return "ready() true; " + ", ".join(out)
    finally:
        await cortex.aclose()


async def _cut_error(base: str, auth: tuple[str, str] | None, cut: Any) -> str:
    from utinix.cortex.catalogue import load_catalogue
    from utinix.cortex.client import VLLMCortex
    from utinix.cortex.ports import ChatAlias, Message

    os.environ["UTINIX_CORTEX_URL_REASON"] = base
    cortex = VLLMCortex(load_catalogue(CATALOGUE), proxy_auth=auth)
    try:
        n = 0
        async for _ in cortex.stream(ChatAlias.REASON, [Message("user", "Count from 1 to 400.")],
                                     max_tokens=1000):
            n += 1
            if n == 5:
                cut()
        return "no error (stream completed)"
    except Exception as exc:  # noqa: BLE001 - the point is to report which error surfaces
        return type(exc).__name__
    finally:
        await cortex.aclose()


async def check_upstream_cut() -> str:
    # Direct path: a throwaway TCP relay to vLLM that we kill mid-stream.
    relay = subprocess.Popen(
        ["python3", "-c", _TCP_RELAY, "127.0.0.1", "18990", "127.0.0.1", DIRECT.rsplit(":", 1)[1]]
    )
    await asyncio.sleep(1)
    direct = await _cut_error("http://127.0.0.1:18990", None, relay.kill)
    relay.wait()
    # Proxy path: stop the vllm-relay container mid-stream, then start it again.
    stop = lambda: subprocess.Popen(["docker", "kill", "utinix-litellm-relay"],  # noqa: E731
                                    stdout=subprocess.DEVNULL)
    proxied = await _cut_error(PROXY, (PROXY, KEY), stop)
    await asyncio.sleep(2)
    subprocess.run(["docker", "start", "utinix-litellm-relay"], check=True, stdout=subprocess.DEVNULL)
    assert direct == proxied, f"direct cut -> {direct}; proxy cut -> {proxied}"
    return f"both raise {proxied}"


async def check_ttft(c: httpx.AsyncClient) -> str:
    res = {}
    for name, base, hdr in (("direct", DIRECT, None), ("proxy", PROXY, AUTH)):
        ttfts: list[float] = []
        for _ in range(3):
            outs = await asyncio.gather(*(_stream(c, base, _body(), hdr) for _ in range(10)))
            ttfts += [o["ttft"] for o in outs if o["ttft"] is not None]
        res[name] = (statistics.median(ttfts), max(ttfts), len(ttfts))
    (dp50, dmax, _), (pp50, pmax, n) = res["direct"], res["proxy"]
    assert pp50 < 3.0, f"proxy p50 {pp50:.2f}s misses the 3 s target"
    return (f"p50 direct={dp50*1000:.0f}ms proxy={pp50*1000:.0f}ms (+{(pp50-dp50)*1000:.0f}ms); "
            f"max direct={dmax*1000:.0f}ms proxy={pmax*1000:.0f}ms; n={n} each")


_TCP_RELAY = """
import socket, sys, threading
lh, lp, uh, up = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); srv.bind((lh, lp)); srv.listen()
def pipe(a, b):
    try:
        while (d := a.recv(65536)): b.sendall(d)
    except OSError: pass
    finally:
        for s in (a, b):
            try: s.close()
            except OSError: pass
while True:
    c, _ = srv.accept(); u = socket.create_connection((uh, up))
    threading.Thread(target=pipe, args=(c, u), daemon=True).start()
    threading.Thread(target=pipe, args=(u, c), daemon=True).start()
"""


async def main() -> int:
    failed = 0
    async with httpx.AsyncClient() as c:
        checks: list[tuple[str, Any]] = [
            ("usage passes through", lambda: check_text_and_usage(c)),
            ("reasoning tokens pass through (#264)", lambda: check_reasoning(c)),
            ("strict json_schema through the proxy", lambda: check_json_schema(c)),
            ("client hang-up frees the vLLM slot", lambda: check_hangup_frees_slot(c)),
            ("VLLMCortex(proxy_auth) end to end", check_cortex_end_to_end),
            ("upstream cut mid-stream: same Cortex error", check_upstream_cut),
            ("TTFT at 10 concurrent", lambda: check_ttft(c)),
        ]
        for name, fn in checks:
            try:
                print(f"PASS  {name}: {await fn()}", flush=True)
            except Exception as exc:  # noqa: BLE001 - report every check, then fail at the end
                failed += 1
                print(f"FAIL  {name}: {type(exc).__name__}: {exc}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
