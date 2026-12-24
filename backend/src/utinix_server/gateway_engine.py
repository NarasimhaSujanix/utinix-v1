"""The gateway-engine switch (ADR 0027): send chat generation via the LiteLLM proxy, or not.

``UTINIX_GATEWAY_ENGINE=litellm`` points the Cortex ``reason`` server at the LiteLLM proxy by
setting ``UTINIX_CORTEX_URL_REASON``, the per-server override ``Catalogue.base_url`` already
honours. Nothing else changes: Conduit's admission pipeline and ``VLLMCortex`` are untouched, and
the embed, rerank and guard servers keep calling vLLM directly (the proxy serves only the
generation server). The default, ``vllm``, leaves the environment alone, so rolling back is
unsetting one variable. Any other value fails start-up rather than silently picking an engine,
and so does an operator-set ``UTINIX_CORTEX_URL_REASON`` that points elsewhere (never overridden).

The proxy refuses calls without its master key. ``proxy_auth`` reads it (``UTINIX_LITELLM_KEY``)
and the composition root hands ``(proxy URL, key)`` to ``VLLMCortex(proxy_auth=...)``; Cortex
sends it to the proxy's origin only. No HTTP code lives here (the httpx wall).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Literal

ENGINE_ENV = "UTINIX_GATEWAY_ENGINE"
PROXY_URL_ENV = "UTINIX_LITELLM_PROXY_URL"
DEFAULT_PROXY_URL = "http://172.30.27.10:4000"  # fixed address on the internal network (compose)
REASON_OVERRIDE_ENV = "UTINIX_CORTEX_URL_REASON"
KEY_ENV = "UTINIX_LITELLM_KEY"

type Engine = Literal["vllm", "litellm"]


def apply_gateway_engine(env: Mapping[str, str]) -> Engine:
    """Apply the engine named in ``env`` to ``os.environ`` and return it."""
    engine = env.get(ENGINE_ENV, "vllm")
    if engine == "vllm":
        return "vllm"
    if engine == "litellm":
        proxy = _proxy_url(env)
        current = os.environ.get(REASON_OVERRIDE_ENV)
        if current is not None and current.rstrip("/") != proxy:
            msg = (
                f"{REASON_OVERRIDE_ENV} is set to {current!r}; unset it to use {ENGINE_ENV}=litellm"
            )
            raise ValueError(msg)
        os.environ[REASON_OVERRIDE_ENV] = proxy
        return "litellm"
    msg = f"{ENGINE_ENV} must be 'vllm' or 'litellm', not {engine!r}"
    raise ValueError(msg)


def proxy_auth(env: Mapping[str, str]) -> tuple[str, str] | None:
    """``(proxy URL, key)`` for ``VLLMCortex(proxy_auth=...)``, or ``None`` unless litellm."""
    if env.get(ENGINE_ENV, "vllm") != "litellm":
        return None
    key = env.get(KEY_ENV, "")
    if not key:
        msg = (
            f"{KEY_ENV} must be set when {ENGINE_ENV}=litellm (the proxy refuses calls without it)"
        )
        raise ValueError(msg)
    return (_proxy_url(env), key)


def _proxy_url(env: Mapping[str, str]) -> str:
    return env.get(PROXY_URL_ENV, DEFAULT_PROXY_URL).rstrip("/")
