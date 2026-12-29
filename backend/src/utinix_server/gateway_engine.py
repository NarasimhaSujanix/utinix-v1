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

``UTINIX_CLAUDE=on`` (ADR 0030) also points the catalogue's external ``claude`` model at the proxy,
so the ``claude`` alias has an address. It is refused unless the engine is ``litellm``: Claude is
reached only through the proxy. Off (the default), the alias has no address at all.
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
# The departments' LiteLLM keys (#578), written by the #577 sync job; read only with litellm.
KEYS_FILE_ENV = "UTINIX_LITELLM_KEYS_FILE"
CLAUDE_ENV = "UTINIX_CLAUDE"
CLAUDE_URL_ENV = "UTINIX_CORTEX_URL_CLAUDE"

type Engine = Literal["vllm", "litellm"]


def apply_gateway_engine(env: Mapping[str, str]) -> Engine:
    """Apply the engine named in ``env`` to ``os.environ`` and return it."""
    engine = env.get(ENGINE_ENV, "vllm")
    if engine == "vllm":
        return "vllm"
    if engine == "litellm":
        proxy = _proxy_url(env)
        overrides = [REASON_OVERRIDE_ENV]
        if claude_enabled(env):
            overrides.append(CLAUDE_URL_ENV)
        for name in overrides:
            current = os.environ.get(name)
            if current is not None and current.rstrip("/") != proxy:
                msg = f"{name} is set to {current!r}; unset it to use {ENGINE_ENV}=litellm"
                raise ValueError(msg)
        for name in overrides:
            os.environ[name] = proxy
        return "litellm"
    msg = f"{ENGINE_ENV} must be 'vllm' or 'litellm', not {engine!r}"
    raise ValueError(msg)


def claude_enabled(env: Mapping[str, str]) -> bool:
    """True when ``UTINIX_CLAUDE=on``: the model menu may offer Claude (ADR 0030).

    Anything but ``on`` or ``off`` fails start-up, and so does ``on`` without the LiteLLM engine.
    """
    value = env.get(CLAUDE_ENV, "off")
    if value == "off":
        return False
    if value != "on":
        msg = f"{CLAUDE_ENV} must be 'on' or 'off', not {value!r}"
        raise ValueError(msg)
    if env.get(ENGINE_ENV, "vllm") != "litellm":
        msg = f"{CLAUDE_ENV}=on needs {ENGINE_ENV}=litellm: Claude is reached only via the proxy"
        raise ValueError(msg)
    return True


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
