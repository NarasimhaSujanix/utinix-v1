"""Start-up of the Utinix_AI_DGX_Spark containers (deploy/dgx-spark/stack.py)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
import yaml

_FOLDER = Path(__file__).resolve().parents[4] / "deploy" / "dgx-spark"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dgx_spark_stack", _FOLDER / "stack.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stack = _load()


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    (tmp_path / "s").mkdir()
    (tmp_path / "d").mkdir()
    values = {"STACK_SECRETS": str(tmp_path / "s"), "STACK_DB_SECRET": str(tmp_path / "d")}
    stack.make_secrets(values)
    return values


def test_secrets_are_made_once_and_kept(env: dict[str, str], tmp_path: Path) -> None:
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    stack.make_secrets(env)
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before
    assert len(before) == 5
    assert len((tmp_path / "s" / "hmac-key").read_bytes()) == 32


def test_a_password_needs_no_quoting(env: dict[str, str], tmp_path: Path) -> None:
    for login, _, _ in stack.LOGINS:
        assert re.fullmatch(r"[A-Za-z0-9_-]{32}", (tmp_path / "s" / login).read_text())


def test_each_process_gets_only_its_own_login(env: dict[str, str]) -> None:
    api, worker = stack.process_env("api", env), stack.process_env("lens-worker", env)
    assert "utinix_stack_api:" in api["UTINIX_DATABASE_URL"]
    assert api["UTINIX_AUDIT_DATABASE_URL"].endswith("/utinix_audit")
    assert "UTINIX_WORKER_DATABASE_URL" not in api
    assert "utinix_stack_worker:" in worker["UTINIX_WORKER_DATABASE_URL"]
    assert not {"UTINIX_DATABASE_URL", "UTINIX_HMAC_KEY_FILE", "UTINIX_DEV_IDENTITY"} & set(worker)


def test_the_development_user_is_off_once_sign_in_is_configured(env: dict[str, str]) -> None:
    assert stack.process_env("api", env)["UTINIX_DEV_IDENTITY"] == "1"
    signed_in = stack.process_env("api", {**env, "UTINIX_OIDC_ISSUER": "https://id.example/r"})
    assert "UTINIX_DEV_IDENTITY" not in signed_in


def test_an_empty_setting_from_compose_is_not_a_value(env: dict[str, str]) -> None:
    settings = stack.process_env("lens-worker", {**env, "UTINIX_DEV_ORG_ID": "", "A": "1"})
    assert settings["UTINIX_DEV_ORG_ID"] == stack.ORG_ID
    assert settings["A"] == "1"


def _services(name: str) -> dict[str, dict[str, Any]]:
    return yaml.safe_load((_FOLDER / name).read_text(encoding="utf-8"))["services"]


def test_nothing_is_published_beyond_this_machine_by_default() -> None:
    # The API has no sign-in until Keycloak is set, and page pictures are not masked yet (I-6).
    files = [path.name for path in _FOLDER.glob("compose*.yaml")]
    assert "compose.yaml" in files
    for file in files:
        for name, service in _services(file).items():
            for port in cast("list[str]", service.get("ports", [])):
                assert port.startswith("127.0.0.1:"), (file, name)


@pytest.mark.parametrize("name", ["embed", "rerank", "guard"])
def test_the_model_servers_are_the_ones_in_the_catalogue(name: str) -> None:
    # Documents are embedded and searched with the same model, or search quietly gets worse.
    catalogue = yaml.safe_load(
        (_FOLDER.parent / "cortex" / "catalogue.yaml").read_text(encoding="utf-8")
    )["servers"][name]
    command = cast("list[str]", _services("compose.models.yaml")[name]["command"])
    assert f"--model={catalogue['model']}" in command
    assert f"--revision={catalogue['revision']}" in command
    script = (_FOLDER / "fetch-models.sh").read_text(encoding="utf-8")
    assert f"{catalogue['model']}@{catalogue['revision']}" in script


@pytest.mark.parametrize("name", ["ocr", "clamav"])
def test_a_program_that_ignores_the_stop_signal_gets_an_init(name: str) -> None:
    # On the Spark both ran on for 10 minutes after `docker compose down -t 840`.
    assert _services("compose.yaml")[name]["init"] is True


def test_the_weights_are_fetched_with_uvs_own_python() -> None:
    # On the Spark uvx took the machine's miniconda Python 3.14 and stopped on a missing `venv`.
    script = (_FOLDER / "fetch-models.sh").read_text(encoding="utf-8")
    calls = [line for line in script.splitlines() if "uvx " in line and not line.startswith("#")]
    assert calls
    assert all("--managed-python --python 3.13 " in line for line in calls)


def test_the_second_ocr_reader_is_started_only_when_asked_for() -> None:
    # It takes GPU memory every other model on the card would like to have.
    assert "OCR_INDIC_URL" not in _services("compose.yaml")["ocr"]["environment"]
    added = _services("compose.indic.yaml")
    assert added["ocr"]["environment"] == {"OCR_INDIC_URL": "http://indic:8118/v1"}
    assert added["ocr"]["depends_on"] == {"indic": {"condition": "service_healthy"}}
    # Hardened, offline and on the network with no way out: all as the vision model beside it.
    assert added["indic"]["extends"] == {"file": "compose.yaml", "service": "vlm"}
    assert not {"networks", "ports", "environment"} & set(added["indic"])


def test_the_second_ocr_reader_is_the_pinned_one_under_the_name_the_service_asks_for() -> None:
    lens = _FOLDER.parent / "lens"
    service = (lens / "ocr" / "service.py").read_text(encoding="utf-8")
    name = re.search(r'^INDIC_MODEL = "(.+)"$', service, re.M)
    assert name is not None
    command = cast("list[str]", _services("compose.indic.yaml")["indic"]["command"])
    assert f"--served-model-name={name[1]}" in command
    pins = (lens / "ocr-weights-indic.sha256").read_text(encoding="utf-8")
    pinned = re.search(r"^# repo (\S+) revision ([0-9a-f]{40})$", pins, re.M)
    assert pinned is not None
    script = (_FOLDER / "fetch-models.sh").read_text(encoding="utf-8")
    assert f"fetch {pinned[1]} {pinned[2]}" in script
    assert "model.safetensors" in pins
