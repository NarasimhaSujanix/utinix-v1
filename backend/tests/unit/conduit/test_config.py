"""Gateway config: locked AD-GW-11 policies, startup validation, no drift from the catalogue."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from utinix.conduit.config import (
    ALIAS_MAX_CONCURRENT,
    CATALOGUE_CONTEXT_TOKENS,
    CATALOGUE_MAX_TOKENS,
    CATALOGUE_SERVER,
    CATALOGUE_THINKING_BUDGET,
    EXTERNAL_ALIASES,
    EXTERNAL_MAX_CONCURRENT,
    HMAC_KEY_ENV,
    QUESTION_ALIASES,
    GatewayConfig,
    general_route,
)
from utinix.conduit.ports import Route
from utinix.cortex.ports import ChatAlias

KEY = b"k" * 32
CATALOGUE = Path(__file__).resolve().parents[4] / "deploy" / "cortex" / "catalogue.yaml"


def test_defaults_are_the_p0_gateway() -> None:
    cfg = GatewayConfig(hmac_key=KEY)

    # The gateway routes the generation aliases; the guard safety alias is Cortex-direct.
    assert cfg.route == Route(
        "general", frozenset({ChatAlias.REASON, ChatAlias.DRAFT, ChatAlias.SWIFT})
    )
    # Safety models are never gatewayed: guard stays out of the route by construction, and this
    # survives any future loosening of the equality assert above (Conduit review on #376).
    assert ChatAlias.GUARD not in cfg.route.aliases
    assert cfg.max_concurrent_generations == 32
    assert cfg.overload_retry_after_s == 2
    assert cfg.sovereign_mode is True
    assert cfg.retention_days == 180


def _catalogue() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(CATALOGUE.read_text(encoding="utf-8"))
    return data


def test_output_caps_match_the_cortex_catalogue() -> None:
    aliases = _catalogue()["aliases"]

    for alias, cap in CATALOGUE_MAX_TOKENS.items():
        assert aliases[alias.value]["max_tokens"] == cap, alias


def test_thinking_budgets_match_the_cortex_catalogue() -> None:
    aliases = _catalogue()["aliases"]

    for alias in ChatAlias:
        assert aliases[alias.value].get("thinking_budget") == CATALOGUE_THINKING_BUDGET.get(alias)


def test_servers_and_context_window_match_the_cortex_catalogue() -> None:
    cat = _catalogue()

    for alias, server in CATALOGUE_SERVER.items():
        assert cat["aliases"][alias.value]["server"] == server, alias
    for server in set(CATALOGUE_SERVER.values()):
        if server in cat.get("external", {}):
            # An outside model's window is its own; the gateway's limit must fit inside it.
            assert cat["external"][server]["max_model_len"] >= CATALOGUE_CONTEXT_TOKENS
        else:
            assert cat["servers"][server]["max_model_len"] == CATALOGUE_CONTEXT_TOKENS


def test_external_aliases_are_exactly_the_catalogue_external_models() -> None:
    cat = _catalogue()
    external = {a for a, spec in cat["aliases"].items() if spec["server"] in cat["external"]}

    assert {a.value for a in EXTERNAL_ALIASES} == external == {"claude"}


def test_claude_is_off_the_route_unless_the_deployment_allows_it() -> None:
    # ADR 0030: the default route is our own models only.
    assert ChatAlias.CLAUDE not in GatewayConfig(hmac_key=KEY).route.aliases
    # An external alias on the route without the explicit switch fails at startup.
    with pytest.raises(ValueError, match="external_models"):
        GatewayConfig(hmac_key=KEY, route=general_route(external=True))
    on = GatewayConfig(hmac_key=KEY, route=general_route(external=True), external_models=True)
    assert on.route.aliases == frozenset(
        {ChatAlias.REASON, ChatAlias.DRAFT, ChatAlias.SWIFT, ChatAlias.CLAUDE}
    )
    assert on.alias_server[ChatAlias.CLAUDE] == "claude"  # its own circuit breaker
    assert ChatAlias.GUARD not in on.route.aliases


def test_cortex_limits_are_cross_checked_at_startup() -> None:
    with pytest.raises(ValueError, match="thinking_budget"):
        GatewayConfig(hmac_key=KEY, thinking_budget={ChatAlias.DRAFT: 8192})
    with pytest.raises(ValueError, match="alias_server"):
        GatewayConfig(hmac_key=KEY, alias_server={ChatAlias.REASON: "reason"})
    with pytest.raises(ValueError, match="max_context_tokens"):
        GatewayConfig(hmac_key=KEY, max_context_tokens=8192)


def test_hmac_key_never_appears_in_repr() -> None:
    cfg = GatewayConfig(hmac_key=bytes(range(32)))

    assert bytes(range(32)).hex() not in repr(cfg)
    assert "hmac_key" not in repr(cfg)


def test_short_hmac_key_fails_at_startup() -> None:
    with pytest.raises(ValueError, match="at least 32 bytes"):
        GatewayConfig(hmac_key=b"k" * 31)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("sovereign_mode", False, "sovereign mode is locked on"),
        ("retention_days", 90, "fixed at 180 days"),
    ],
)
def test_ad_gw_11_policies_cannot_be_switched(field: str, value: object, message: str) -> None:
    kwargs: dict[str, Any] = {field: value}
    with pytest.raises(ValueError, match=message):
        GatewayConfig(hmac_key=KEY, **kwargs)


@pytest.mark.parametrize(
    "field",
    [
        "max_concurrent_generations",
        "overload_retry_after_s",
        "max_messages",
        "max_input_chars",
        "generation_timeout_s",
        "policy_cache_ttl_s",
        "policy_timeout_s",
        "request_log_timeout_s",
        "circuit_failure_threshold",
        "circuit_cooldown_s",
    ],
)
@pytest.mark.parametrize("value", [0, -1])
def test_non_positive_limits_are_rejected(field: str, value: int) -> None:
    kwargs: dict[str, Any] = {field: value}
    with pytest.raises(ValueError, match="must be positive"):
        GatewayConfig(hmac_key=KEY, **kwargs)


def test_route_must_allow_an_alias_with_a_known_output_cap() -> None:
    with pytest.raises(ValueError, match="at least one alias"):
        GatewayConfig(hmac_key=KEY, route=Route("general", frozenset()))
    with pytest.raises(ValueError, match="max_output_tokens"):
        GatewayConfig(hmac_key=KEY, max_output_tokens={ChatAlias.REASON: 1024})
    with pytest.raises(ValueError, match="must be positive"):
        GatewayConfig(hmac_key=KEY, max_output_tokens={**CATALOGUE_MAX_TOKENS, ChatAlias.SWIFT: 0})


def test_from_env_reads_a_hex_key() -> None:
    cfg = GatewayConfig.from_env({HMAC_KEY_ENV: "ab" * 32})

    assert cfg.hmac_key == bytes.fromhex("ab" * 32)


@pytest.mark.parametrize("env", [{}, {HMAC_KEY_ENV: ""}, {HMAC_KEY_ENV: "ab" * 16}])
def test_from_env_refuses_a_missing_or_short_key(env: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="at least 32 bytes"):
        GatewayConfig.from_env(env)


def test_from_env_refuses_a_non_hex_key() -> None:
    with pytest.raises(ValueError, match="must be hex"):
        GatewayConfig.from_env({HMAC_KEY_ENV: "not-hex" * 10})


def test_outside_models_have_their_own_tighter_cap() -> None:
    assert ALIAS_MAX_CONCURRENT == {ChatAlias.CLAUDE: EXTERNAL_MAX_CONCURRENT}
    assert EXTERNAL_MAX_CONCURRENT == 8
    assert GatewayConfig(hmac_key=KEY).alias_max_concurrent == ALIAS_MAX_CONCURRENT
    with pytest.raises(ValueError, match="alias cap"):
        GatewayConfig(hmac_key=KEY, alias_max_concurrent={ChatAlias.CLAUDE: 0})
    with pytest.raises(ValueError, match="alias cap"):  # above the global 32 it would never bind
        GatewayConfig(hmac_key=KEY, alias_max_concurrent={ChatAlias.CLAUDE: 33})


def test_only_answer_calls_count_as_questions() -> None:
    """POL-GW-01 counts questions: the sorting and rewrite call (swift) is not a second one."""
    assert GatewayConfig(hmac_key=KEY).request_counted_aliases == QUESTION_ALIASES
    assert {ChatAlias.REASON, ChatAlias.DRAFT, ChatAlias.CLAUDE} == QUESTION_ALIASES
