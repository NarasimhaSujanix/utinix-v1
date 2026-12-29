"""The LiteLLM proxy config is generated from the Cortex catalogue, never hand-edited (ADR 0027)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import yaml

from utinix.conduit.config import EXTERNAL_MAX_CONCURRENT, GatewayConfig
from utinix.cortex.catalogue import load_catalogue
from utinix_server.litellm_config import PROXY_TIMEOUT_S, render_litellm_config

REPO = Path(__file__).resolve().parents[3]
CAT = REPO / "deploy" / "cortex" / "catalogue.yaml"
COMMITTED = REPO / "deploy" / "litellm" / "litellm-config.yaml"
COMMITTED_CLAUDE = REPO / "deploy" / "litellm" / "litellm-config.claude.yaml"


def _cfg() -> dict[str, Any]:
    return render_litellm_config(load_catalogue(CAT))


def test_model_list_is_exactly_the_gateway_servers() -> None:
    model_list = cast(list[dict[str, Any]], _cfg()["model_list"])
    assert {m["model_name"] for m in model_list} == {"reason"}  # not guard, embed or rerank
    (m,) = model_list
    assert m["litellm_params"]["model"] == "openai/reason"
    assert m["litellm_params"]["api_base"] == "os.environ/FORGE_REASON_BASE"
    # The per-deployment cap is the one LiteLLM 1.115 enforces (verified: peak 32 at vLLM).
    assert m["litellm_params"]["max_parallel_requests"] == 32


def test_sovereign_and_backstop_settings() -> None:
    cfg = _cfg()
    s = cast(dict[str, Any], cfg["litellm_settings"])
    assert s["turn_off_message_logging"] is True
    assert s["telemetry"] is False
    assert s["success_callback"] == []
    assert s["failure_callback"] == []
    assert s["callbacks"] == []
    g = cast(dict[str, Any], cfg["general_settings"])
    # global_max_parallel_requests / max_parallel_requests here are IGNORED by LiteLLM 1.115
    # (verified: all requests reached vLLM at once), so they must not be relied on.
    assert "global_max_parallel_requests" not in g
    assert "max_parallel_requests" not in g
    # No prompt every 5 minutes with no user asking.
    assert g == {"background_health_checks": False}


def test_the_proxy_never_retries_never_parks_a_model_and_gives_up_last() -> None:
    """The proxy must not do Conduit's jobs a second time, or do them first (29 Dec review)."""
    r = cast(dict[str, Any], _cfg()["router_settings"])
    assert r["num_retries"] == 0  # a retry is a second load, or a second bill
    assert r["disable_cooldowns"] is True  # Conduit's breaker pauses a failing model
    # Cortex's deadlines, then Conduit's backstop, then the proxy: ours always fire first.
    backstop = GatewayConfig.__dataclass_fields__["generation_timeout_s"].default
    assert isinstance(backstop, float)
    assert r["timeout"] == PROXY_TIMEOUT_S > backstop


def test_committed_config_matches_generator() -> None:
    assert yaml.safe_load(COMMITTED.read_text(encoding="utf-8")) == _cfg()


# ----------------------------------------------------------------------------- Claude (ADR 0030)


def _claude_cfg() -> dict[str, Any]:
    return render_litellm_config(load_catalogue(CAT), external=True)


def test_the_default_config_has_no_outside_model() -> None:
    model_list = cast(list[dict[str, Any]], _cfg()["model_list"])
    assert all(not m["litellm_params"]["model"].startswith("anthropic/") for m in model_list)


def test_the_claude_config_adds_claude_and_keeps_our_model_identical() -> None:
    local = cast(list[dict[str, Any]], _cfg()["model_list"])
    model_list = cast(list[dict[str, Any]], _claude_cfg()["model_list"])
    assert model_list[: len(local)] == local  # reason still goes to our vLLM, unchanged
    (claude,) = [m for m in model_list if m["model_name"] == "claude"]
    params = claude["litellm_params"]
    assert params["model"] == "anthropic/claude-haiku-5-5"
    # Key and address come from the compose override's environment, never this file.
    assert params["api_key"] == "os.environ/ANTHROPIC_API_KEY"
    assert params["api_base"] == "os.environ/ANTHROPIC_API_BASE"
    # The same number as Conduit's own Claude cap: Conduit refuses the 9th at once, so this
    # backstop never disagrees with it (29 Dec review).
    assert params["max_parallel_requests"] == EXTERNAL_MAX_CONCURRENT == 8
    # No prompt every 5 minutes to a provider no user asked.
    assert claude["model_info"] == {"disable_background_health_check": True}


def test_the_claude_config_never_retries_and_keeps_the_sovereign_settings() -> None:
    cfg = _claude_cfg()
    # The same pinned settings as our own config: no retry (a second bill), no cooldown, and a
    # timeout that gives up only after Conduit's backstop.
    assert cfg["router_settings"] == _cfg()["router_settings"]
    assert cfg["router_settings"]["num_retries"] == 0
    assert cfg["general_settings"] == _cfg()["general_settings"]  # no background prompt
    assert cfg["litellm_settings"] == _cfg()["litellm_settings"]  # content logging stays off


def test_committed_claude_config_matches_generator() -> None:
    assert yaml.safe_load(COMMITTED_CLAUDE.read_text(encoding="utf-8")) == _claude_cfg()


def test_the_claude_override_is_the_only_way_out() -> None:
    compose = yaml.safe_load((REPO / "deploy/litellm/docker-compose.yaml").read_text("utf-8"))
    override = yaml.safe_load(
        (REPO / "deploy/litellm/docker-compose.claude.yaml").read_text("utf-8")
    )
    assert compose["networks"]["litellm"]["internal"] is True  # the default has no way out
    litellm = override["services"]["litellm"]
    assert "networks" not in litellm  # the override adds no network: still internal only
    assert litellm["extra_hosts"] == ["api.anthropic.com:172.30.27.1"]
    relay = override["services"]["anthropic-relay"]
    assert relay["read_only"] is True
    assert relay["cap_drop"] == ["ALL"]
    assert "@sha256:" in relay["image"]
    conf = (REPO / "deploy/litellm/anthropic-relay.conf").read_text("utf-8")
    assert "listen 172.30.27.1:8443;" in conf
    assert "api.anthropic.com  api.anthropic.com:443;" in conf
    assert "default            unix:/tmp/refused.sock;" in conf
