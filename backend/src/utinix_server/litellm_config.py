"""Render the LiteLLM proxy config from the Cortex catalogue (ADR 0027).

The proxy config is generated, never hand-edited, so the served models live in one place
(``deploy/cortex/catalogue.yaml``). Regenerate with:

    uv run python -m utinix_server.litellm_config > ../deploy/litellm/litellm-config.yaml
    uv run python -m utinix_server.litellm_config --claude \
        > ../deploy/litellm/litellm-config.claude.yaml

A unit test fails if either committed file drifts from this output.

The default file serves our own models only. The ``--claude`` file adds the catalogue's external
models (ADR 0030); the proxy reads it only when started with ``docker-compose.claude.yaml``, which
also brings the provider key and the one way out (an SNI relay to ``api.anthropic.com``).

Only the gateway's chat server(s) are listed: Cortex sends the *server* name as the model for
every generation alias, so reason/draft/swift are one entry, and the per-alias vLLM fields
(``enable_thinking``, ``thinking_token_budget``) pass through the proxy in the request body
(verified by ``deploy/litellm/smoke.py``). Embed, rerank and guard stay direct to vLLM.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from utinix.conduit.config import CATALOGUE_SERVER, EXTERNAL_MAX_CONCURRENT
from utinix.cortex.catalogue import Catalogue, Price, load_catalogue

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
# Spend-log retention (#585, I-11): LiteLLM deletes spend rows older than 180 days, the same period
# as our request log, so the nightly comparison always finds both sides. Open source (no licence
# check); it runs only when LiteLLM has its own database (`utinix litellm db on`), else is inert.
SPEND_LOG_RETENTION = "180d"
_GENERAL_SETTINGS: dict[str, object] = {
    "background_health_checks": False,
    "maximum_spend_logs_retention_period": SPEND_LOG_RETENTION,
    "maximum_spend_logs_retention_interval": "1d",
}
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
# Calls to an outside provider at once. Conduit's own cap (the same value) refuses the next one
# at once; this per-deployment cap is only the backstop, so the two never disagree.
_MAX_PARALLEL_EXTERNAL = EXTERNAL_MAX_CONCURRENT
# The provider's key and address come from the compose override's environment, never this file.
_PROVIDER_ENV = {"anthropic": "ANTHROPIC"}


def _priced(params: dict[str, object], price: Price | None) -> dict[str, object]:
    """Add the catalogue's price, per token, so the proxy can meter spend and hold budgets."""
    if price is not None:
        params["input_cost_per_token"] = price.input_per_mtok / 1_000_000
        params["output_cost_per_token"] = price.output_per_mtok / 1_000_000
    return params


def render_litellm_config(cat: Catalogue, *, external: bool = False) -> dict[str, object]:
    """The proxy config for the gateway's chat servers in ``cat``; with ``external``, also the
    catalogue's outside models (ADR 0030)."""
    servers = sorted(name for name in set(CATALOGUE_SERVER.values()) if name in cat.servers)
    model_list: list[dict[str, object]] = [
        {
            "model_name": name,
            "litellm_params": _priced(
                {
                    "model": f"openai/{name}",
                    "api_base": f"os.environ/FORGE_{name.upper().replace('-', '_')}_BASE",
                    "api_key": "sk-no-auth",  # vLLM is unauthenticated on the private LAN
                    "max_parallel_requests": _MAX_PARALLEL_PER_DEPLOYMENT,
                },
                cat.servers[name].price,
            ),
        }
        for name in servers
    ]
    config: dict[str, object] = {
        "version": "1",
        "model_list": model_list,
        "litellm_settings": dict(_LITELLM_SETTINGS),
        "general_settings": dict(_GENERAL_SETTINGS),
        "router_settings": dict(_ROUTER_SETTINGS),
    }
    if external:
        for name, ext in sorted(cat.external.items()):
            env = _PROVIDER_ENV[ext.provider.value]
            model_list.append(
                {
                    "model_name": name,
                    "litellm_params": _priced(
                        {
                            "model": f"{ext.provider.value}/{ext.model}",
                            "api_key": f"os.environ/{env}_API_KEY",
                            "api_base": f"os.environ/{env}_API_BASE",  # the SNI relay
                            "max_parallel_requests": _MAX_PARALLEL_EXTERNAL,
                            # ADR 0030: no identity leaves the premises. Conduit's `user` field
                            # (the HMAC, #578) stays at the proxy for budgets; the provider call
                            # drops it, so Anthropic never gets a per-user id.
                            "additional_drop_params": ["user"],
                        },
                        ext.price,
                    ),
                    # The 5-minute background check sends a real prompt: to a provider that is
                    # egress and a bill with no user asking. Conduit's breaker covers failures.
                    "model_info": {"disable_background_health_check": True},
                }
            )
        # No router override here: the pinned settings above (no retry, which would be a second
        # bill at a provider; no cooldown; the 360 s timeout) already apply to every config.
    return config


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    external = "--claude" in args
    paths = [a for a in args if a != "--claude"]
    path = Path(paths[0]) if paths else _DEFAULT_CATALOGUE
    flag, out = ("", "litellm-config.yaml")
    if external:
        flag, out = (" --claude", "litellm-config.claude.yaml")
    sys.stdout.write(
        "# GENERATED from deploy/cortex/catalogue.yaml - do not edit (ADR 0027, ADR 0030).\n"
        f"# Regenerate: uv run python -m utinix_server.litellm_config{flag} > "
        f"../deploy/litellm/{out}\n"
    )
    config = render_litellm_config(load_catalogue(path), external=external)
    text: str = yaml.safe_dump(config, sort_keys=False)  # pyright: ignore[reportUnknownMemberType] - stub overloads
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def pinned_settings() -> tuple[int, int, bool, bool]:
    """The settings every generated proxy config carries (#620), for the admin console:
    (timeout in seconds, retries, cooldowns on, background health checks on)."""
    return (
        PROXY_TIMEOUT_S,
        int(str(_ROUTER_SETTINGS["num_retries"])),
        not _ROUTER_SETTINGS["disable_cooldowns"],
        bool(_GENERAL_SETTINGS["background_health_checks"]),
    )
