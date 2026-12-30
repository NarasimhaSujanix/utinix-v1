"""The LiteLLM proxy config is generated from the Cortex catalogue, never hand-edited (ADR 0027)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import yaml

from utinix.conduit.config import EXTERNAL_MAX_CONCURRENT, GatewayConfig
from utinix.cortex.catalogue import Price, load_catalogue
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
    assert g == {
        "background_health_checks": False,
        # #585: spend rows kept 180 days, like our request log (I-11); cleaned daily.
        "maximum_spend_logs_retention_period": "180d",
        "maximum_spend_logs_retention_interval": "1d",
    }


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


def test_no_user_id_reaches_the_outside_provider() -> None:
    """ADR 0030 / #578: the proxy keeps the user HMAC for budgets; the Claude call drops it."""
    (claude,) = [m for m in _claude_cfg()["model_list"] if m["model_name"] == "claude"]
    assert claude["litellm_params"]["additional_drop_params"] == ["user"]
    ours = _cfg()["model_list"]
    assert all("additional_drop_params" not in m["litellm_params"] for m in ours)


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


def test_a_catalogue_price_becomes_a_per_token_cost() -> None:
    """ADR 0033: the proxy meters spend and holds budgets with the catalogue's price."""
    cat = load_catalogue(CAT)
    priced = cat.servers["reason"].model_copy(
        update={"price": Price(input_per_mtok=20, output_per_mtok=80)}
    )
    cat = cat.model_copy(update={"servers": {**cat.servers, "reason": priced}})
    params = cast(list[dict[str, Any]], render_litellm_config(cat)["model_list"])[0][
        "litellm_params"
    ]
    assert params["input_cost_per_token"] == 20 / 1_000_000
    assert params["output_cost_per_token"] == 80 / 1_000_000
    # No price set (today's catalogue): no cost fields, so nothing is metered by accident.
    unpriced = cast(list[dict[str, Any]], _cfg()["model_list"])[0]["litellm_params"]
    assert "input_cost_per_token" not in unpriced


def test_the_database_override_is_separate_internal_and_keeps_no_prompts() -> None:
    base = yaml.safe_load((REPO / "deploy/litellm/docker-compose.yaml").read_text("utf-8"))
    db = yaml.safe_load((REPO / "deploy/litellm/docker-compose.db.yaml").read_text("utf-8"))
    assert "DATABASE_URL" not in base["services"]["litellm"]["environment"]  # off by default
    env = db["services"]["litellm"]["environment"]
    assert "@172.30.27.20:5432/litellm" in env["DATABASE_URL"]  # its own database, not Vault's
    assert "${LITELLM_DB_PASSWORD:?" in env["DATABASE_URL"]  # never a password in the repo
    assert env["STORE_PROMPTS_IN_SPEND_LOGS"] == "False"  # I-1
    pg = db["services"]["litellm-db"]
    assert "ports" not in pg  # no host port
    assert list(pg["networks"]) == ["litellm"]  # the internal network only
    assert "@sha256:" in pg["image"]
    assert pg["read_only"] is True
    assert pg["cap_drop"] == ["ALL"]
    assert pg["user"] == "999:999"
