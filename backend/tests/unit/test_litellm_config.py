"""The LiteLLM proxy config is generated from the Cortex catalogue, never hand-edited (ADR 0027)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import yaml

from utinix.cortex.catalogue import load_catalogue
from utinix_server.litellm_config import render_litellm_config

REPO = Path(__file__).resolve().parents[3]
CAT = REPO / "deploy" / "cortex" / "catalogue.yaml"
COMMITTED = REPO / "deploy" / "litellm" / "litellm-config.yaml"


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
    assert g["background_health_checks"] is True


def test_committed_config_matches_generator() -> None:
    assert yaml.safe_load(COMMITTED.read_text(encoding="utf-8")) == _cfg()
