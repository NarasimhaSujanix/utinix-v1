"""Start-up wiring in utinix_server.main (#73).

Pins the behaviours the audit-sink + HMAC-key-stability fix brings:

- ``UTINIX_HMAC_KEY_FILE`` is loaded, not regenerated, so audit and gateway HMACs stay linkable
  across restarts;
- ``UTINIX_AUDIT_DATABASE_URL`` wires a real ``AuditRepository`` into ``ChatServices.audit``;
- dev identity may skip audit with a warning, but non-dev refuses to start without it;
- a missing / malformed HMAC key file is refused outside dev.

The vault factories are patched to object stubs — the fix is start-up logic, not Postgres
behaviour, and the Postgres adapters have their own integration tests.
"""

from __future__ import annotations

import contextlib
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from utinix.api.shield_adapters import VaultDecisionSink
from utinix.vault.ports import AuditEvent
from utinix_server import main as server_main
from utinix_server.main import (
    StartupError,
    audit_repository_from_env,
    chat_services_from_env,
    load_hmac_key,
)


class _StubAuditRepository:
    """Satisfies ``AuditRepository`` structurally; records nothing."""

    async def record(self, event: AuditEvent) -> None:
        del event

    async def record_tool_call(self, call: object) -> None:
        del call


def _patch_vault(monkeypatch: pytest.MonkeyPatch, *, audit: object | None = None) -> list[str]:
    """Replace every real Vault factory ``chat_services_from_env`` calls with a stub.

    Returns the list of URLs ``vault.create_engine`` was asked to open, so tests can prove the
    audit DB connection is actually requested with the env URL.
    """
    engine_urls: list[str] = []

    def fake_engine(url: str) -> object:
        engine_urls.append(url)
        return object()

    def fake_audit(_engine: object) -> object:
        return audit if audit is not None else _StubAuditRepository()

    def fake_retrieval(_engine: object) -> object:
        return object()

    def fake_gateway_repo(_engine: object, _org: UUID) -> object:
        return object()

    def fake_cortex(_catalogue: object) -> object:
        return object()

    def fake_load_catalogue(_path: object) -> object:
        # Shaped enough for _build_shield's `"guard" in catalogue.aliases` check; no guard here,
        # so the chat FSM's Shield gate stays a no-op in this audit-focused test.
        return SimpleNamespace(aliases={})

    def fake_gateway(*_a: object, **_kw: object) -> object:
        return object()

    monkeypatch.setattr(server_main.vault, "create_engine", fake_engine)
    monkeypatch.setattr(server_main.vault, "create_audit_repository", fake_audit)
    monkeypatch.setattr(server_main.vault, "create_retrieval", fake_retrieval)
    monkeypatch.setattr(server_main.vault, "create_gateway_request_repository", fake_gateway_repo)
    monkeypatch.setattr(server_main.vault, "create_shield_decision_repository", fake_gateway_repo)
    monkeypatch.setattr(server_main, "VLLMCortex", fake_cortex)
    monkeypatch.setattr(server_main, "load_catalogue", fake_load_catalogue)
    monkeypatch.setattr(server_main, "Gateway", fake_gateway)
    return engine_urls


def _hmac_file(tmp_path: Path) -> Path:
    path = tmp_path / "hmac.key"
    path.write_bytes(b"k" * 32)
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    return path


def _dev_env(
    *,
    hmac_file: Path | None,
    audit_url: str | None,
    user: str = "alice",
    org: str = "00000000-0000-0000-0000-000000000001",
) -> dict[str, str]:
    env: dict[str, str] = {
        "UTINIX_DATABASE_URL": "postgresql+psycopg://u:p@h/db",
        "UTINIX_DEV_IDENTITY": "1",
        "UTINIX_DEV_USER": user,
        "UTINIX_DEV_ORG_ID": org,
        "UTINIX_DEV_GROUPS": "billing",
    }
    if hmac_file is not None:
        env["UTINIX_HMAC_KEY_FILE"] = str(hmac_file)
    if audit_url is not None:
        env["UTINIX_AUDIT_DATABASE_URL"] = audit_url
    return env


# ---- HMAC key loader ---------------------------------------------------


def test_hmac_key_file_is_loaded_not_regenerated(tmp_path: Path) -> None:
    key_file = _hmac_file(tmp_path)
    env = {"UTINIX_HMAC_KEY_FILE": str(key_file), "UTINIX_DEV_IDENTITY": "1"}

    assert load_hmac_key(env) == b"k" * 32
    # Loading again returns the same bytes, so actor_hmac stays stable across restarts.
    assert load_hmac_key(env) == b"k" * 32


def test_hmac_key_file_generated_in_dev_if_missing(tmp_path: Path) -> None:
    key_file = tmp_path / "hmac.key"
    env = {"UTINIX_HMAC_KEY_FILE": str(key_file), "UTINIX_DEV_IDENTITY": "1"}

    first = load_hmac_key(env)

    assert key_file.exists()
    assert len(first) == 32
    assert load_hmac_key(env) == first  # second call returns the same bytes


def test_hmac_key_refuses_to_start_without_env_in_non_dev() -> None:
    with pytest.raises(StartupError, match="UTINIX_HMAC_KEY_FILE is not set"):
        load_hmac_key({})


def test_hmac_key_refuses_missing_file_in_non_dev(tmp_path: Path) -> None:
    env = {"UTINIX_HMAC_KEY_FILE": str(tmp_path / "missing")}
    with pytest.raises(StartupError, match="missing"):
        load_hmac_key(env)


def test_hmac_key_refuses_wrong_length(tmp_path: Path) -> None:
    short = tmp_path / "short.key"
    short.write_bytes(b"short")
    env = {"UTINIX_HMAC_KEY_FILE": str(short), "UTINIX_DEV_IDENTITY": "1"}
    with pytest.raises(StartupError, match="32 raw bytes"):
        load_hmac_key(env)


@pytest.mark.skipif(not hasattr(stat, "S_IRWXG"), reason="posix permissions")
def test_hmac_key_refuses_group_readable_in_non_dev(tmp_path: Path) -> None:
    key_file = _hmac_file(tmp_path)
    try:
        key_file.chmod(0o644)
    except OSError:
        pytest.skip("filesystem does not honour chmod")
    env = {"UTINIX_HMAC_KEY_FILE": str(key_file)}
    with pytest.raises(StartupError, match="chmod 600"):
        load_hmac_key(env)


# ---- Audit repository loader -------------------------------------------


def test_audit_repository_is_built_from_the_env_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    urls = _patch_vault(monkeypatch)
    env = _dev_env(
        hmac_file=_hmac_file(tmp_path),
        audit_url="postgresql+psycopg://audit_writer:p@h/utinix_audit",
    )

    repo = audit_repository_from_env(env)

    assert repo is not None
    assert urls == ["postgresql+psycopg://audit_writer:p@h/utinix_audit"]


def test_audit_repository_none_in_dev_without_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _patch_vault(monkeypatch)
    env = _dev_env(hmac_file=_hmac_file(tmp_path), audit_url=None)

    repo = audit_repository_from_env(env)

    assert repo is None
    assert any("server.audit.disabled" in rec.message for rec in caplog.records)


def test_audit_repository_refuses_to_start_without_url_in_non_dev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_vault(monkeypatch)
    with pytest.raises(StartupError, match="UTINIX_AUDIT_DATABASE_URL"):
        audit_repository_from_env({})


# ---- End-to-end: chat_services_from_env plugs audit into ChatServices ---


def test_chat_services_wires_audit_repo_into_chatservices(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stub_repo = _StubAuditRepository()
    _patch_vault(monkeypatch, audit=stub_repo)
    env = _dev_env(
        hmac_file=_hmac_file(tmp_path),
        audit_url="postgresql+psycopg://audit_writer:p@h/utinix_audit",
    )

    services = chat_services_from_env(env)

    assert services is not None
    # The G1 port is connected to the real sink now, not NoopAuditSink in ports_for.
    assert services.audit is stub_repo
    # And the HMAC key comes from the file, so ``actor_hmac`` stays stable across restarts.
    assert services.hmac_key == b"k" * 32


def test_chat_services_returns_none_without_database_url(tmp_path: Path) -> None:
    """An operator that forgot to set the DB URL keeps the old 503 behaviour, not a crash."""
    env: dict[str, Any] = {"UTINIX_HMAC_KEY_FILE": str(_hmac_file(tmp_path))}
    assert chat_services_from_env(env) is None


# ---- Shield decisions go to Vault's decision log (AD-SF-11) ------------


def _capture_shield_ports(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    seen: list[dict[str, object]] = []

    def fake_ports(**kwargs: object) -> object:
        seen.append(kwargs)
        return object()

    monkeypatch.setattr(server_main.shield, "ShieldPorts", fake_ports)

    def stub(*_a: object, **_kw: object) -> object:
        return object()

    monkeypatch.setattr(server_main.shield, "Shield", stub)
    monkeypatch.setattr(server_main, "CortexSafetyClassifier", stub)
    return seen


def test_shield_decisions_are_written_to_vault(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _patch_vault(monkeypatch)

    def guarded_catalogue(_path: object) -> object:
        return SimpleNamespace(aliases={"guard"})

    monkeypatch.setattr(server_main, "load_catalogue", guarded_catalogue)
    seen = _capture_shield_ports(monkeypatch)

    services = chat_services_from_env(_dev_env(hmac_file=_hmac_file(tmp_path), audit_url="x"))

    assert services is not None
    assert [type(p["sink"]) for p in seen] == [VaultDecisionSink]


def test_shield_without_an_org_drops_decisions(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _capture_shield_ports(monkeypatch)
    server_main._build_shield(object(), SimpleNamespace(aliases={"guard"}))  # type: ignore[arg-type] - stubs stand in for Cortex and the catalogue
    assert [type(p["sink"]).__name__ for p in seen] == ["_NullDecisionSink"]
