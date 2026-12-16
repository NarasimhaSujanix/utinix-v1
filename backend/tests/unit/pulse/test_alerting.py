"""Alert email rendering: settings stay outside the repo, the password never enters the config."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from utinix.pulse.alerting import (
    EXAMPLE,
    PASSWORD_IN_CONTAINER,
    SettingsError,
    check_password_file,
    parse_settings,
    render,
    render_config,
)

REPO_DIR = Path(__file__).parents[4] / "deploy" / "pulse" / "alertmanager"
GOOD = """
# utility relay
UTINIX_SMTP_SMARTHOST=relay.example.in:587
UTINIX_SMTP_FROM=utinix-alerts@example.in
UTINIX_ALERT_EMAIL_TO=oncall@example.in, lead@example.in
UTINIX_SMTP_USERNAME=utinix-alerts   # the relay wants a login
"""


def _base() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load((REPO_DIR / "alertmanager.yml").read_text()))


def test_parse_good_settings() -> None:
    s = parse_settings(GOOD)
    assert s.smarthost == "relay.example.in:587"
    assert s.recipients == ("oncall@example.in", "lead@example.in")
    assert s.username == "utinix-alerts"
    assert s.require_tls is True


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (GOOD + "UTINIX_SMTP_PASSWORD=hunter2\n", "own file"),
        (GOOD + "SMTP_SECRET=x\n", "own file"),
        (GOOD + "UTINIX_SMTP_SMARTHOTS=x:1\n", "unknown key"),
        ("UTINIX_SMTP_FROM=a@b.in\n", "missing"),
        (GOOD.replace("relay.example.in:587", "relay.example.in"), "host:port"),
        (GOOD.replace("lead@example.in", "lead"), "not an email"),
        (GOOD + "UTINIX_SMTP_REQUIRE_TLS=maybe\n", "true or false"),
        (GOOD + "just words\n", "KEY=VALUE"),
    ],
)
def test_bad_settings_are_refused(text: str, message: str) -> None:
    with pytest.raises(SettingsError, match=message):
        parse_settings(text)


def test_password_value_never_appears_in_error() -> None:
    with pytest.raises(SettingsError) as err:
        parse_settings(GOOD + "UTINIX_SMTP_PASSWORD=hunter2\n")
    assert "hunter2" not in str(err.value)


def test_no_settings_leaves_repo_config_local_only() -> None:
    config = render_config(_base(), None)
    assert config == _base()
    assert config["route"]["receiver"] == "local"
    assert "global" not in config


def test_email_becomes_default_but_watchdog_stays_local() -> None:
    config = render_config(_base(), EXAMPLE)
    assert config["route"]["receiver"] == "email"
    local_routes = {
        str(r["matchers"]) for r in config["route"]["routes"] if r["receiver"] == "local"
    }
    assert any("Watchdog" in m for m in local_routes)
    assert any('severity="none"' in m for m in local_routes)
    email = next(r for r in config["receivers"] if r["name"] == "email")["email_configs"][0]
    assert email["send_resolved"] is True
    assert email["to"] == "oncall@example.in, lead@example.in"
    assert config["global"]["smtp_auth_password_file"] == PASSWORD_IN_CONTAINER
    assert "smtp_auth_password" not in config["global"]


def test_no_login_means_no_password_file() -> None:
    no_login = parse_settings(GOOD.replace("UTINIX_SMTP_USERNAME", "# UTINIX_SMTP_USERNAME"))
    config = render_config(_base(), no_login)
    assert "smtp_auth_password_file" not in config["global"]


def test_password_file_must_exist_and_be_private(tmp_path: Path) -> None:
    secret = tmp_path / "smtp-password"
    assert "does not exist" in (check_password_file(secret, EXAMPLE) or "")
    secret.write_text("x")
    secret.chmod(0o640)
    assert "chmod 600" in (check_password_file(secret, EXAMPLE) or "")
    secret.chmod(0o600)
    assert check_password_file(secret, EXAMPLE) is None


def test_render_writes_config_and_template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = tmp_path / "alerting.env"
    settings.write_text(GOOD)
    secret = tmp_path / "smtp-password"
    secret.write_text("not-a-real-password")
    secret.chmod(0o600)
    monkeypatch.setenv("UTINIX_SMTP_PASSWORD_FILE", str(secret))
    out = tmp_path / "out"

    summary = render(REPO_DIR, settings, out, "http://192.168.0.127:13000")

    assert "email to 2 recipient(s)" in summary
    rendered = (out / "alertmanager.yml").read_text()
    assert "not-a-real-password" not in rendered
    template = (out / "templates" / "email.tmpl").read_text()
    assert "http://192.168.0.127:13000" in template
    assert "__GRAFANA_URL__" not in template


def test_render_without_settings_is_local(tmp_path: Path) -> None:
    summary = render(REPO_DIR, tmp_path / "missing.env", tmp_path / "out", "http://x:13000")
    assert summary.startswith("alerts: local only")
    assert yaml.safe_load((tmp_path / "out" / "alertmanager.yml").read_text()) == _base()


def test_email_template_prints_no_labels_beyond_name_and_severity() -> None:
    # I-1: the body uses summary/runbook annotations and the two routing labels, nothing else.
    template = (REPO_DIR / "templates" / "email.tmpl").read_text()
    assert ".Labels" not in template
    assert "CommonLabels.alertname" in template
    assert ".Annotations.description" not in template
