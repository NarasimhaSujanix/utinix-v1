"""The catalogue file is valid, pinned, and keeps the box above its memory floor."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from utinix.cortex.budget import main as budget_main
from utinix.cortex.catalogue import (
    REQUIRED_ALIASES,
    Catalogue,
    External,
    Provider,
    ServerKind,
    check_budget,
    load_catalogue,
)
from utinix.cortex.errors import CatalogueError

from .conftest import CATALOGUE


def _write(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "catalogue.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")  # pyright: ignore[reportUnknownMemberType] - types-pyyaml leaves safe_dump partly untyped
    return path


def test_real_catalogue_loads_and_holds_budget(catalogue: Catalogue) -> None:
    report = check_budget(catalogue)
    assert report.ok, report.problems
    assert report.fraction_sum <= catalogue.budget.max_fraction_sum
    assert report.free_gib >= catalogue.budget.floor_gib


def test_every_required_alias_exists_and_points_at_the_right_kind(catalogue: Catalogue) -> None:
    assert catalogue.aliases.keys() >= REQUIRED_ALIASES
    for alias in ("reason", "draft", "swift"):
        assert catalogue.servers[catalogue.aliases[alias].server].kind is ServerKind.CHAT
    assert catalogue.servers[catalogue.aliases["embed"].server].kind is ServerKind.EMBED
    assert catalogue.servers[catalogue.aliases["rerank"].server].kind is ServerKind.RERANK


def test_answer_alias_never_thinks_and_draft_does(catalogue: Catalogue) -> None:
    assert catalogue.aliases["reason"].thinking is False
    assert catalogue.aliases["swift"].thinking is False
    assert catalogue.aliases["draft"].thinking is True


def test_licences_are_permissive(catalogue: Catalogue) -> None:
    allowed = {"apache-2.0", "mit", "bsd-3-clause"}
    for name, server in catalogue.servers.items():
        assert server.licence in allowed, f"{name}: {server.licence} needs counsel (ADR 0002)"


def test_branch_revision_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["servers"]["reason"]["revision"] = "main"
    with pytest.raises(CatalogueError, match="40-character"):
        load_catalogue(_write(tmp_path, data))


def test_unknown_field_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["servers"]["embed"]["gpu_memory_utilisation"] = 0.1  # typo must not be ignored
    with pytest.raises(CatalogueError):
        load_catalogue(_write(tmp_path, data))


def test_alias_on_wrong_server_kind_is_refused(
    tmp_path: Path, catalogue_raw: dict[str, Any]
) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["aliases"]["embed"]["server"] = "reason"
    with pytest.raises(CatalogueError, match="needs a embed server"):
        load_catalogue(_write(tmp_path, data))


def test_missing_alias_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    del data["aliases"]["rerank"]
    with pytest.raises(CatalogueError, match="missing aliases"):
        load_catalogue(_write(tmp_path, data))


def test_duplicate_port_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["servers"]["rerank"]["port"] = data["servers"]["embed"]["port"]
    with pytest.raises(CatalogueError, match="share a port"):
        load_catalogue(_write(tmp_path, data))


def test_fraction_sum_over_cap_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["servers"]["reason"]["gpu_memory_utilization"] = 0.6
    data["servers"]["reason"]["memory_limit_gib"] = 80
    with pytest.raises(CatalogueError, match="fractions sum"):
        load_catalogue(_write(tmp_path, data))


def test_memory_floor_breach_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["budget"]["tenants"]["experiment"] = {"gib": 40, "owner": "someone"}
    with pytest.raises(CatalogueError, match="floor"):
        load_catalogue(_write(tmp_path, data))


def test_limit_below_fraction_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["servers"]["reason"]["memory_limit_gib"] = 20
    with pytest.raises(CatalogueError, match="memory limit"):
        load_catalogue(_write(tmp_path, data))


def test_base_url_uses_cluster_dns_and_env_override(
    catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert catalogue.base_url("reason") == "http://forge-reason.models.svc.cluster.local:8000"
    monkeypatch.setenv("UTINIX_CORTEX_URL_REASON", "http://127.0.0.1:18000/")
    assert catalogue.base_url("reason") == "http://127.0.0.1:18000"


def test_budget_cli_passes_on_real_catalogue(capsys: pytest.CaptureFixture[str]) -> None:
    assert budget_main([str(CATALOGUE)]) == 0
    assert "OK memory budget holds" in capsys.readouterr().out


def test_budget_cli_fails_on_breach(
    tmp_path: Path, catalogue_raw: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["budget"]["floor_gib"] = 200
    assert budget_main([str(_write(tmp_path, data))]) == 1
    assert "FAIL" in capsys.readouterr().err


def test_chat_server_must_pin_kv_cache(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    del data["servers"]["reason"]["kv_cache_gib"]
    with pytest.raises(CatalogueError, match="kv_cache_gib"):
        load_catalogue(_write(tmp_path, data))


def test_kv_cache_larger_than_fraction_is_refused(
    tmp_path: Path, catalogue_raw: dict[str, Any]
) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["servers"]["reason"]["kv_cache_gib"] = 50
    with pytest.raises(CatalogueError, match="kv_cache_gib"):
        load_catalogue(_write(tmp_path, data))


def test_thinking_alias_must_cap_thinking(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    del data["aliases"]["draft"]["thinking_budget"]
    with pytest.raises(CatalogueError, match="thinking_budget"):
        load_catalogue(_write(tmp_path, data))


def test_thinking_budget_must_leave_room_for_answer(
    tmp_path: Path, catalogue_raw: dict[str, Any]
) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["aliases"]["draft"]["thinking_budget"] = data["aliases"]["draft"]["max_tokens"]
    with pytest.raises(CatalogueError, match="leave room"):
        load_catalogue(_write(tmp_path, data))


def test_thinking_alias_needs_a_reasoning_parser(
    tmp_path: Path, catalogue_raw: dict[str, Any]
) -> None:
    catalogue_raw["servers"]["reason"].pop("reasoning_parser")
    with pytest.raises(CatalogueError, match="reasoning_parser"):
        load_catalogue(_write(tmp_path, catalogue_raw))


def test_first_token_deadline_cannot_exceed_total(
    tmp_path: Path, catalogue_raw: dict[str, Any]
) -> None:
    catalogue_raw["aliases"]["reason"]["first_token_timeout_s"] = 999
    with pytest.raises(CatalogueError, match="first_token_timeout_s"):
        load_catalogue(_write(tmp_path, catalogue_raw))


def test_rerank_server_must_pin_kv_cache(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    catalogue_raw["servers"]["rerank"].pop("kv_cache_gib")
    with pytest.raises(CatalogueError, match="kv_cache_gib"):
        load_catalogue(_write(tmp_path, catalogue_raw))


def test_candidates_are_outside_the_production_budget(catalogue: Catalogue) -> None:
    candidates = {n for n, s in catalogue.servers.items() if s.candidate}
    assert candidates == {"gemma-e2b", "gemma-e4b", "granite-h-1b"}
    assert candidates.isdisjoint(catalogue.production_servers)
    without = catalogue.model_copy(update={"servers": dict(catalogue.production_servers)})
    assert check_budget(catalogue) == check_budget(without)


def test_no_alias_may_use_a_candidate(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["aliases"]["swift"]["server"] = "gemma-e2b"
    with pytest.raises(CatalogueError, match="candidate"):
        load_catalogue(_write(tmp_path, data))


def test_candidate_limits_are_still_checked(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["servers"]["gemma-e4b"]["memory_limit_gib"] = 5
    with pytest.raises(CatalogueError, match="gemma-e4b: memory limit"):
        load_catalogue(_write(tmp_path, data))


# ----------------------------------------------------------------------------- external models


def test_claude_is_an_external_model_outside_the_box(catalogue: Catalogue) -> None:
    name, model, alias = catalogue.server_for("claude")
    assert name == "claude"
    assert isinstance(model, External)
    assert model.provider is Provider.ANTHROPIC
    assert catalogue.is_external("claude")
    assert not catalogue.is_external("reason")
    assert alias.thinking is False
    # Nothing of it runs here: not a server, so not in the budget, the manifests or ready().
    assert "claude" not in catalogue.servers
    assert "claude" not in catalogue.production_servers


@pytest.mark.parametrize("alias", ["reason", "swift", "draft", "guard"])
def test_answers_and_the_safety_check_never_move_to_an_external_model(
    tmp_path: Path, catalogue_raw: dict[str, Any], alias: str
) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["aliases"][alias]["server"] = "claude"
    with pytest.raises(CatalogueError, match="must be served on the box"):
        load_catalogue(_write(tmp_path, data))


def test_an_external_alias_cannot_think(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["aliases"]["claude"].update(thinking=True, thinking_budget=512)
    with pytest.raises(CatalogueError, match="cannot think"):
        load_catalogue(_write(tmp_path, data))


def test_an_external_model_cannot_share_a_server_name(
    tmp_path: Path, catalogue_raw: dict[str, Any]
) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["external"]["reason"] = data["external"]["claude"]
    with pytest.raises(CatalogueError, match="both as a server and as an external model"):
        load_catalogue(_write(tmp_path, data))


def test_an_unknown_provider_is_refused(tmp_path: Path, catalogue_raw: dict[str, Any]) -> None:
    data = copy.deepcopy(catalogue_raw)
    data["external"]["claude"]["provider"] = "openai"
    with pytest.raises(CatalogueError):
        load_catalogue(_write(tmp_path, data))


def test_the_only_outside_model_is_claude_haiku(
    tmp_path: Path, catalogue: Catalogue, catalogue_raw: dict[str, Any]
) -> None:
    """Lead's rule: whatever a user picks, we call Haiku. A larger model cannot be configured."""
    assert catalogue.external["claude"].model.startswith("claude-haiku-")
    for bigger in ("claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5"):
        data = copy.deepcopy(catalogue_raw)
        data["external"]["claude"]["model"] = bigger
        with pytest.raises(CatalogueError, match="only claude-haiku-"):
            load_catalogue(_write(tmp_path, data))
