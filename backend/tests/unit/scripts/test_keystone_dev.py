"""`cli/utinix keystone up`: the container has the theme that the realm asks for (SH-13)."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

CLI = Path(__file__).resolve().parents[4] / "cli"
THEME = CLI.parent / "deploy" / "keystone" / "themes" / "utinix"
PUBLIC = "https://192.0.2.10:18443"


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    """Where `up` copies the theme; the container mounts this, never the checkout."""
    return tmp_path / "state" / "keycloak-theme"


@pytest.fixture
def dev(monkeypatch: pytest.MonkeyPatch, copy: Path) -> Any:
    monkeypatch.setattr(sys, "path", [str(CLI), *sys.path])  # the scripts import each other
    monkeypatch.setenv("UTINIX_LAN_HOST", "192.0.2.10")  # else the import probes the network
    module = importlib.import_module("keystone_dev")
    monkeypatch.setattr(module.lan_proxy, "KEYCLOAK_URL", PUBLIC)
    monkeypatch.setattr(module, "secret", "test-{}".format)
    monkeypatch.setattr(module, "THEME_COPY", copy)
    return module


def mount(copy: Path) -> str:
    return f"{copy}:/opt/keycloak/themes/utinix:ro"


def start(dev: Any, monkeypatch: pytest.MonkeyPatch, inspected: str | None) -> list[list[str]]:
    """The docker commands after `inspect`, which answers `inspected` (None: no container)."""
    calls: list[list[str]] = []

    def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        if args[0] == "inspect":
            return subprocess.CompletedProcess(args, int(inspected is None), inspected or "", "")
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(dev, "_docker", docker)
    dev._start_container()
    return calls


def test_a_new_container_mounts_the_theme_copy_read_only(
    dev: Any, monkeypatch: pytest.MonkeyPatch, copy: Path
) -> None:
    [run] = start(dev, monkeypatch, None)
    assert run[0] == "run"
    assert run[run.index("-v") + 1] == mount(copy)
    assert f"utinix.theme={copy}" in run
    assert (copy / "login" / "theme.properties").read_bytes() == (
        THEME / "login" / "theme.properties"
    ).read_bytes()


def test_up_refreshes_the_copy_in_place(
    dev: Any, monkeypatch: pytest.MonkeyPatch, copy: Path
) -> None:
    copy.mkdir(parents=True)
    (copy / "old.ftl").write_text("left from an older theme")
    (copy / "login").mkdir()
    (copy / "login" / "stale.css").write_text("x")
    folder = copy.stat().st_ino  # a running container's mount points at this folder
    start(dev, monkeypatch, f"true|{PUBLIC}|{copy}\n")
    assert copy.stat().st_ino == folder
    assert not (copy / "old.ftl").exists()
    assert not (copy / "login" / "stale.css").exists()
    assert sorted(p.relative_to(copy) for p in copy.rglob("*")) == sorted(
        p.relative_to(THEME) for p in THEME.rglob("*")
    )


@pytest.mark.parametrize(
    "theme",
    ["", str(THEME), "{copy}"],
    ids=["no theme mount", "a checkout's folder", "another address"],
)
def test_a_container_made_differently_is_made_again(
    dev: Any, monkeypatch: pytest.MonkeyPatch, copy: Path, theme: str
) -> None:
    public = "https://198.51.100.1:18443" if theme == "{copy}" else PUBLIC
    removed, run = start(dev, monkeypatch, f"true|{public}|{theme.format(copy=copy)}\n")
    assert removed == ["rm", "-f", "utinix-keycloak"]
    assert mount(copy) in run


@pytest.mark.parametrize(("running", "expected"), [("true", []), ("false", ["start"])])
def test_a_matching_container_is_kept(
    dev: Any, monkeypatch: pytest.MonkeyPatch, copy: Path, running: str, expected: list[str]
) -> None:
    calls = start(dev, monkeypatch, f"{running}|{PUBLIC}|{copy}\n")
    assert [c[0] for c in calls] == expected


def test_the_realm_uses_the_theme_and_keeps_sign_up_off(dev: Any) -> None:
    sent: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"attributes": []})
        sent.append(json.loads(request.content))
        return httpx.Response(201 if request.method == "POST" else 204)

    with httpx.Client(base_url="http://kc", transport=httpx.MockTransport(answer)) as http:
        dev._realm(SimpleNamespace(http=http))
    assert sent[0]["loginTheme"] == THEME.name
    assert sent[0]["registrationAllowed"] is False
