"""Render the LiteLLM proxy config from the Cortex catalogue (ADR 0027).

The proxy config is generated, never hand-edited, so the served models live in one place
(``deploy/cortex/catalogue.yaml``). Regenerate with:

    uv run python -m utinix_server.litellm_config > ../deploy/litellm/litellm-config.yaml

A unit test fails if the committed file drifts from this output.

Only the gateway's chat server(s) are listed: Cortex sends the *server* name as the model for
every generation alias, so reason/draft/swift are one entry, and the per-alias vLLM fields
(``enable_thinking``, ``thinking_token_budget``) pass through the proxy in the request body
(verified by ``deploy/litellm/smoke.py``). Embed, rerank and guard stay direct to vLLM.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from utinix.conduit.config import CATALOGUE_SERVER
from utinix.cortex.catalogue import Catalogue, load_catalogue

_DEFAULT_CATALOGUE = Path(__file__).resolve().parents[3] / "deploy" / "cortex" / "catalogue.yaml"

# Sovereign posture, as verified in deploy/litellm/README.md ("Verified (Task 1)").
_LITELLM_SETTINGS: dict[str, object] = {
    "turn_off_message_logging": True,  # I-1: never store prompts or responses
    "telemetry": False,  # no usage beacons off the box
    "success_callback": [],
    "failure_callback": [],
    "callbacks": [],
    "drop_params": True,  # verified not to strip the vLLM extensions
}
# No background health check: it sent a real prompt to every model every 5 minutes, with no user
# asking. Health is `/health/readiness` plus Conduit's circuit breaker. Never probe the proxy's
# plain `/health`: with this off, it calls every model on each request.
_GENERAL_SETTINGS: dict[str, object] = {"background_health_checks": False}
# Conduit's backstop deadline (GatewayConfig.generation_timeout_s, 330 s) plus a margin. The
# proxy's own default is far longer; pinned so it always gives up *after* Cortex and Conduit, never
# before them (a shorter proxy timeout would cut answers with an error Conduit cannot explain).
PROXY_TIMEOUT_S = 360
# Never retry a generation (Cortex's rule): a retry doubles the load, or the bill at a provider.
# No cooldown: measured on 1.112.1, one failed call parks a model and the next caller gets a false
# 429 "busy" instead of the real error. Conduit's circuit breaker does this job.
_ROUTER_SETTINGS: dict[str, object] = {
    "num_retries": 0,
    "disable_cooldowns": True,
    "timeout": PROXY_TIMEOUT_S,
}
# Backstop concurrency cap per deployment (Conduit's 32-permit stays authoritative and sheds
# first). Verified on LiteLLM 1.115 and on the pinned 1.112.1 (Spark A: 40 sent, 32 at vLLM, 8 got
# 429): the per-deployment `max_parallel_requests` caps in-flight
# requests at vLLM (queues briefly, then 429); `general_settings.global_max_parallel_requests` and
# `general_settings.max_parallel_requests` are ignored. In-memory, so --num_workers 1.
_MAX_PARALLEL_PER_DEPLOYMENT = 32


def render_litellm_config(cat: Catalogue) -> dict[str, object]:
    """The proxy config for the gateway's chat servers in ``cat``."""
    servers = sorted(name for name in set(CATALOGUE_SERVER.values()) if name in cat.servers)
    model_list = [
        {
            "model_name": name,
            "litellm_params": {
                "model": f"openai/{name}",
                "api_base": f"os.environ/FORGE_{name.upper().replace('-', '_')}_BASE",
                "api_key": "sk-no-auth",  # vLLM is unauthenticated on the private LAN
                "max_parallel_requests": _MAX_PARALLEL_PER_DEPLOYMENT,
            },
        }
        for name in servers
    ]
    return {
        "version": "1",
        "model_list": model_list,
        "litellm_settings": dict(_LITELLM_SETTINGS),
        "general_settings": dict(_GENERAL_SETTINGS),
        "router_settings": dict(_ROUTER_SETTINGS),
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0]) if args else _DEFAULT_CATALOGUE
    sys.stdout.write(
        "# GENERATED from deploy/cortex/catalogue.yaml - do not edit (ADR 0027).\n"
        "# Regenerate: uv run python -m utinix_server.litellm_config > "
        "../deploy/litellm/litellm-config.yaml\n"
    )
    text: str = yaml.safe_dump(render_litellm_config(load_catalogue(path)), sort_keys=False)  # pyright: ignore[reportUnknownMemberType] - stub overloads
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
