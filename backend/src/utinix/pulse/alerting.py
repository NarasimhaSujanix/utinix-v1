"""Render the Alertmanager config Pulse runs: the repo copy, plus email if set up on this machine.

    python -m utinix.pulse.alerting <repo alertmanager dir> <settings file> <output dir>
    python -m utinix.pulse.alerting --example <repo alertmanager dir> <output dir>

``--example`` renders with made-up settings so ``make pulse-check`` can validate the email
config with amtool on any machine.

The settings file lives outside the repo (default ``~/.config/utinix/alerting.env``) and is
written by a human, never by code or an agent::

    UTINIX_SMTP_SMARTHOST=relay.example.in:587
    UTINIX_SMTP_FROM=utinix-alerts@example.in
    UTINIX_ALERT_EMAIL_TO=oncall@example.in, lead@example.in
    UTINIX_SMTP_USERNAME=utinix-alerts        # optional: only if the relay wants a login
    UTINIX_SMTP_REQUIRE_TLS=true              # optional, default true

No settings file: the repo copy is written unchanged and nothing leaves the box. The SMTP
password is never read here and never written into the config: it sits in its own file
(``UTINIX_SMTP_PASSWORD_FILE``, mode 600), which compose mounts read-only and Alertmanager
reads itself.
"""

from __future__ import annotations

import copy
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PASSWORD_IN_CONTAINER = "/run/secrets/smtp-password"  # noqa: S105 - a path, not a password
TEMPLATES_IN_CONTAINER = "/etc/alertmanager/templates/*.tmpl"
GRAFANA_PLACEHOLDER = "__GRAFANA_URL__"

_REQUIRED = ("UTINIX_SMTP_SMARTHOST", "UTINIX_SMTP_FROM", "UTINIX_ALERT_EMAIL_TO")
_OPTIONAL = ("UTINIX_SMTP_USERNAME", "UTINIX_SMTP_REQUIRE_TLS")
_SMARTHOST = re.compile(r"^[A-Za-z0-9.-]{1,253}:\d{1,5}$")
_EMAIL = re.compile(r"^[^@\s,<>\"]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+$")


class SettingsError(ValueError):
    """The alerting settings file is wrong; the message says which line or key."""


@dataclass(frozen=True)
class EmailSettings:
    smarthost: str
    sender: str
    recipients: tuple[str, ...]
    username: str | None
    require_tls: bool


def parse_settings(text: str) -> EmailSettings:
    """Parse KEY=VALUE lines. Unknown keys and anything password-like are refused."""
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep:
            raise SettingsError(f"line {number}: expected KEY=VALUE")
        if "PASS" in key.upper() or "SECRET" in key.upper():
            raise SettingsError(
                f"line {number}: the password belongs in its own file (UTINIX_SMTP_PASSWORD_FILE)"
            )
        if key not in _REQUIRED + _OPTIONAL:
            raise SettingsError(f"line {number}: unknown key {key!r}")
        values[key] = value.split(" #", 1)[0].strip().strip("'\"")
    missing = [k for k in _REQUIRED if not values.get(k)]
    if missing:
        raise SettingsError(f"missing {', '.join(missing)}")

    smarthost = values["UTINIX_SMTP_SMARTHOST"]
    if not _SMARTHOST.match(smarthost):
        raise SettingsError("UTINIX_SMTP_SMARTHOST must be host:port")
    sender = values["UTINIX_SMTP_FROM"]
    recipients = tuple(r.strip() for r in values["UTINIX_ALERT_EMAIL_TO"].split(",") if r.strip())
    for address in (sender, *recipients):
        if not _EMAIL.match(address):
            raise SettingsError(f"not an email address: {address!r}")
    tls = values.get("UTINIX_SMTP_REQUIRE_TLS", "true").lower()
    if tls not in {"true", "false"}:
        raise SettingsError("UTINIX_SMTP_REQUIRE_TLS must be true or false")
    return EmailSettings(
        smarthost=smarthost,
        sender=sender,
        recipients=recipients,
        username=values.get("UTINIX_SMTP_USERNAME") or None,
        require_tls=tls == "true",
    )


def render_config(base: dict[str, Any], email: EmailSettings | None) -> dict[str, Any]:
    """The repo config with email as the default receiver. Watchdog and severity=none stay local."""
    config = copy.deepcopy(base)
    if email is None:
        return config
    smtp: dict[str, Any] = {
        "smtp_smarthost": email.smarthost,
        "smtp_from": email.sender,
        "smtp_hello": "utinix-pulse",
        "smtp_require_tls": email.require_tls,
    }
    if email.username:
        smtp["smtp_auth_username"] = email.username
        smtp["smtp_auth_password_file"] = PASSWORD_IN_CONTAINER
    config["global"] = {**config.get("global", {}), **smtp}
    config["templates"] = [TEMPLATES_IN_CONTAINER]
    config["receivers"] = [r for r in config["receivers"] if r["name"] != "email"] + [
        {
            "name": "email",
            "email_configs": [
                {
                    "to": ", ".join(email.recipients),
                    "send_resolved": True,
                    "headers": {"Subject": '{{ template "utinix.email.subject" . }}'},
                    "text": '{{ template "utinix.email.text" . }}',
                    "html": "",
                }
            ],
        }
    ]
    config["route"]["receiver"] = "email"
    return config


def check_password_file(path: Path, email: EmailSettings | None) -> str | None:
    """A problem with the password file, or None. Looks at its mode only, never its content."""
    if email is None or email.username is None:
        return None
    if not path.is_file():
        return f"UTINIX_SMTP_USERNAME is set but {path} does not exist"
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return f"{path} is readable by others: chmod 600 {path}"
    return None


def _dump(config: dict[str, Any]) -> str:
    # types-pyyaml leaves safe_dump's overloads partially unknown; the result is a str.
    text: str = yaml.safe_dump(config, sort_keys=False)  # pyright: ignore[reportUnknownMemberType] - stub overloads
    return text


def _write(path: Path, text: str) -> None:
    # Replace in place: the output directory is bind-mounted, so it must never be recreated.
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def render(repo_dir: Path, settings_file: Path, out_dir: Path, grafana_url: str) -> str:
    """Write the config Alertmanager runs; return a one-line summary for the operator."""
    base = yaml.safe_load((repo_dir / "alertmanager.yml").read_text(encoding="utf-8"))
    email = (
        parse_settings(settings_file.read_text(encoding="utf-8"))
        if settings_file.is_file()
        else None
    )
    password_file = Path(os.environ.get("UTINIX_SMTP_PASSWORD_FILE", "/nonexistent"))
    problem = check_password_file(password_file, email)
    if problem:
        raise SettingsError(problem)

    (out_dir / "templates").mkdir(parents=True, exist_ok=True)
    _write(out_dir / "alertmanager.yml", _dump(render_config(base, email)))
    for template in sorted((repo_dir / "templates").glob("*.tmpl")):
        text = template.read_text(encoding="utf-8").replace(GRAFANA_PLACEHOLDER, grafana_url)
        _write(out_dir / "templates" / template.name, text)
    if email is None:
        return f"alerts: local only (no {settings_file})"
    login = "with login" if email.username else "no login"
    return f"alerts: email to {len(email.recipients)} recipient(s) via {email.smarthost}, {login}"


EXAMPLE = EmailSettings(
    smarthost="relay.example.in:587",
    sender="utinix-alerts@example.in",
    recipients=("oncall@example.in", "lead@example.in"),
    username="utinix-alerts",
    require_tls=True,
)


def render_example(repo_dir: Path, out_dir: Path) -> str:
    base = yaml.safe_load((repo_dir / "alertmanager.yml").read_text(encoding="utf-8"))
    (out_dir / "templates").mkdir(parents=True, exist_ok=True)
    _write(out_dir / "alertmanager.yml", _dump(render_config(base, EXAMPLE)))
    for template in sorted((repo_dir / "templates").glob("*.tmpl")):
        _write(out_dir / "templates" / template.name, template.read_text(encoding="utf-8"))
    return f"example email config written to {out_dir}"


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "--example":
        sys.stdout.write(render_example(Path(argv[1]), Path(argv[2])) + "\n")
        return 0
    if len(argv) != 3:
        sys.stderr.write(__doc__ or "")
        return 2
    grafana_url = os.environ.get("UTINIX_GRAFANA_URL", "http://localhost:13000")
    try:
        summary = render(Path(argv[0]), Path(argv[1]), Path(argv[2]), grafana_url)
    except SettingsError as exc:
        sys.stderr.write(f"alerting settings: {exc}\n")
        return 1
    sys.stdout.write(summary + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
