"""The LiteLLM sync job (#577): its files, and its guards on the fake proxy and directory."""

from __future__ import annotations

import json
import stat
import uuid
from pathlib import Path

import pytest

from utinix.conduit.api import TeamBudget, department_keys_from_file
from utinix.conduit.fakes import FakeLiteLLMAdmin
from utinix.vault.fakes import FakeDepartmentDirectory
from utinix_server.litellm_sync import (
    SyncSettingsError,
    main,
    read_budgets,
    read_keys,
    read_secret,
    sync,
    write_keys,
)


def test_a_secret_others_can_read_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "master"
    path.write_text("sk-master\n", encoding="utf-8")
    path.chmod(0o644)
    with pytest.raises(SyncSettingsError, match="chmod 600"):
        read_secret(path)
    path.chmod(0o600)
    assert read_secret(path) == "sk-master"


def test_budgets_come_only_from_the_leads_file(tmp_path: Path) -> None:
    path = tmp_path / "budgets.yaml"
    path.write_text(
        "internal_monthly: 5000\nexternal_monthly: 1000.5\noutside_departments: [IT]\n",
        encoding="utf-8",
    )
    internal, external, outside = read_budgets(path)
    assert (internal.max_budget, external.max_budget, outside) == (5000.0, 1000.5, ["IT"])


@pytest.mark.parametrize(
    "text",
    ["[]", "internal_monthly: 5000\n", "internal_monthly: yes\nexternal_monthly: 1\n"],
)
def test_a_wrong_budgets_file_stops_the_job(tmp_path: Path, text: str) -> None:
    path = tmp_path / "budgets.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SyncSettingsError):
        read_budgets(path)


def test_the_key_file_is_mode_600_and_the_api_reads_it(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    keys = {("Billing", False): "sk-b", ("Billing", True): "sk-b-ext", ("HR", False): "sk-h"}
    write_keys(path, keys)

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_keys(path) == keys
    api = department_keys_from_file(path)  # the same format #578's reader expects
    assert api.key_for("billing", external=True) == "sk-b-ext"
    assert json.loads(path.read_text(encoding="utf-8"))["departments"]["HR"] == {"internal": "sk-h"}
    assert list(tmp_path.iterdir()) == [path]  # no temporary file left behind


def test_no_key_file_yet_means_no_known_keys(tmp_path: Path) -> None:
    assert read_keys(tmp_path / "keys.json") == {}


# ---- the run's guards, with the fake proxy and directory --------------------------------------

ORG = uuid.uuid4()
BUDGETS = (TeamBudget(5000), TeamBudget(1000), ["IT"])
MODELS = (["reason"], ["claude"])


async def _run(
    admin: FakeLiteLLMAdmin, codes: list[str], keys: Path, *, allow_delete: bool = False
) -> dict[str, int]:
    directory = FakeDepartmentDirectory({ORG: codes})
    return await sync(
        admin,
        directory,
        org=ORG,
        budgets=BUDGETS,
        models=MODELS,
        keys_file=keys,
        allow_delete=allow_delete,
    )


async def test_a_run_writes_one_key_per_team(tmp_path: Path) -> None:
    admin = FakeLiteLLMAdmin()
    counts = await _run(admin, ["Billing", "HR", "IT"], tmp_path / "keys.json")
    assert counts == {"departments": 3, "outside": 1, "keys": 4}
    assert len(read_keys(tmp_path / "keys.json")) == 4


async def test_an_empty_directory_stops_the_run_and_keeps_every_team(tmp_path: Path) -> None:
    admin, keys = FakeLiteLLMAdmin(), tmp_path / "keys.json"
    await _run(admin, ["Billing", "HR", "IT"], keys)
    before = (len(admin.teams_by_id), read_keys(keys))
    with pytest.raises(SyncSettingsError, match="no departments"):
        await _run(admin, [], keys)
    assert (len(admin.teams_by_id), read_keys(keys)) == before


async def test_removing_more_than_one_team_needs_the_allow_flag(tmp_path: Path) -> None:
    admin, keys = FakeLiteLLMAdmin(), tmp_path / "keys.json"
    await _run(admin, ["Billing", "HR", "IT"], keys)
    writes = admin.writes
    with pytest.raises(SyncSettingsError, match="would remove 2 teams"):
        await _run(admin, ["IT"], keys)  # Billing and HR go; IT keeps both its teams
    assert admin.writes == writes  # nothing changed before the stop
    counts = await _run(admin, ["IT"], keys, allow_delete=True)
    assert counts["keys"] == 2


async def test_removing_one_team_needs_no_flag(tmp_path: Path) -> None:
    admin, keys = FakeLiteLLMAdmin(), tmp_path / "keys.json"
    await _run(admin, ["Billing", "HR", "IT"], keys)
    assert (await _run(admin, ["Billing", "IT"], keys))["departments"] == 2


async def test_an_outside_department_gone_from_the_directory_stops_first(tmp_path: Path) -> None:
    """#642 review: IT left the directory but is still listed for outside models. The lead
    gets one clear message before anything changes, not a wrong count and then a crash."""
    admin, keys = FakeLiteLLMAdmin(), tmp_path / "keys.json"
    await _run(admin, ["Billing", "HR", "IT"], keys)
    writes = admin.writes
    with pytest.raises(
        SyncSettingsError, match=r"outside_departments not in the directory: \['IT'\]"
    ):
        await _run(admin, ["Billing", "HR"], keys, allow_delete=True)
    assert admin.writes == writes


@pytest.mark.parametrize("amount", ["0", "-5"])
def test_a_budget_of_zero_or_less_stops_the_job(tmp_path: Path, amount: str) -> None:
    path = tmp_path / "budgets.yaml"
    path.write_text(f"internal_monthly: {amount}\nexternal_monthly: 1\n", encoding="utf-8")
    with pytest.raises(SyncSettingsError, match="more than 0"):
        read_budgets(path)


def test_a_wrong_setting_exits_2_with_one_line_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("UTINIX_ORG_ID", raising=False)
    with pytest.raises(SystemExit) as stop:
        main()
    assert stop.value.code == 2
    assert capsys.readouterr().err.startswith("utinix-litellm-sync: UTINIX_ORG_ID must be set")
