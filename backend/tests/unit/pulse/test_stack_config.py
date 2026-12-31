"""The collector's second allowlist and the Python one stay in step; the stack stays local."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from utinix.pulse.attributes import ALLOWED_KEYS

PULSE = Path(__file__).resolve().parents[4] / "deploy" / "pulse"


def _yaml(name: str) -> Any:
    return yaml.safe_load((PULSE / name).read_text(encoding="utf-8"))


def test_collector_allowlist_covers_python_allowlist() -> None:
    redaction = _yaml("otelcol.yaml")["processors"]["redaction"]
    assert redaction["allow_all_keys"] is False
    missing = ALLOWED_KEYS - set(redaction["allowed_keys"])
    assert not missing, f"add to otelcol.yaml redaction.allowed_keys: {sorted(missing)}"


def test_every_service_is_capped_pinned_and_local() -> None:
    services = _yaml("compose.yaml")["services"]
    total_mib = 0
    for name, svc in services.items():
        assert "@sha256:" in svc["image"], f"{name} must be pinned by digest"
        total_mib += int(str(svc["mem_limit"]).rstrip("m"))
        # Only Grafana may face the office LAN, and only when make pulse-up asks for it.
        assert "0.0.0.0" not in str(svc), f"{name} must bind to 127.0.0.1 only"  # noqa: S104
    assert total_mib <= 4096, f"Pulse stack caps sum to {total_mib} MiB > 4 GiB budget"


def test_log_retention_meets_cert_in() -> None:
    loki = _yaml("loki.yaml")
    assert loki["limits_config"]["retention_period"] == "4320h"
    assert loki["compactor"]["retention_enabled"] is True
    assert loki["analytics"]["reporting_enabled"] is False


def test_grafana_defaults_to_local_and_is_read_only_for_anonymous() -> None:
    env = _yaml("compose.yaml")["services"]["grafana"]["environment"]
    assert env["GF_SERVER_HTTP_ADDR"] == "${UTINIX_GRAFANA_ADDR:-127.0.0.1}"
    assert env["GF_AUTH_ANONYMOUS_ORG_ROLE"] == "Viewer"
    assert env["GF_USERS_VIEWERS_CAN_EDIT"] == "false"


def test_prometheus_reads_every_utinix_process_on_its_own_port() -> None:
    """Lens and chat-file numbers are counted in the workers: unscraped, they read 0 for ever."""
    jobs = {
        job["job_name"]: [t for group in job["static_configs"] for t in group["targets"]]
        for job in _yaml("prometheus/prometheus.yml")["scrape_configs"]
    }
    assert jobs["utinix-api"] == ["127.0.0.1:19464"]
    assert jobs["utinix-lens-worker"] == ["127.0.0.1:19467"]
    assert jobs["utinix-scan-worker"] == ["127.0.0.1:19468"]
    assert jobs["utinix-audit-relay"] == ["127.0.0.1:19469"]
    targets = [target for job in jobs.values() for target in job]
    assert len(targets) == len(set(targets)), "two scrape targets share a port"


def test_the_lens_worker_command_serves_the_port_prometheus_reads() -> None:
    source = (PULSE.parents[1] / "cli" / "dev_chat.py").read_text(encoding="utf-8")
    worker = source.split("def cmd_lens_worker()", 1)[1].split("\ndef ", 1)[0]
    assert '"UTINIX_METRICS_PORT": "19467"' in worker
