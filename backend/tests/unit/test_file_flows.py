"""The two file settings in .env: UTINIX_OBJECT_STORE and UTINIX_FILE_FLOW.

A wrong or half-set value stops start-up; it never falls back to another store or flow."""

from __future__ import annotations

import pytest

from utinix.pulse import METRICS
from utinix.vault import api as vault
from utinix_server.flows import announce, file_flow

S3 = {
    "UTINIX_S3_ENDPOINT": "http://127.0.0.1:8333",
    "UTINIX_S3_ACCESS_KEY": "a",
    "UTINIX_S3_SECRET_KEY": "b",
}


@pytest.mark.parametrize(
    ("env", "kind"),
    [
        ({}, "local"),
        (S3, "seaweedfs"),  # unset: the old rule, so older .env files keep working
        ({"UTINIX_OBJECT_STORE": "local"}, "local"),
        ({"UTINIX_OBJECT_STORE": "local", **S3}, "local"),  # local ignores the S3 settings
        ({"UTINIX_OBJECT_STORE": "SeaweedFS", **S3}, "seaweedfs"),
    ],
)
def test_the_store_is_the_one_named(env: dict[str, str], kind: str) -> None:
    assert vault.object_store_kind(env) == kind


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"UTINIX_OBJECT_STORE": "minio"}, "seaweedfs or local"),
        ({"UTINIX_OBJECT_STORE": "seaweedfs"}, "UTINIX_S3_ENDPOINT"),
        ({"UTINIX_OBJECT_STORE": "seaweedfs", "UTINIX_S3_ENDPOINT": "http://x"}, "ACCESS_KEY"),
        ({"UTINIX_S3_ENDPOINT": "http://x"}, "ACCESS_KEY"),  # half-set: never local disk
    ],
)
def test_a_wrong_store_setting_stops_start_up(env: dict[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        vault.object_store_kind(env)


@pytest.mark.parametrize(
    ("value", "flow"),
    [(None, "normal"), ("normal", "normal"), ("lens", "lens"), (" LENS ", "lens")],
)
def test_the_flow_defaults_to_normal(value: str | None, flow: str) -> None:
    env = {} if value is None else {"UTINIX_FILE_FLOW": value}
    assert file_flow(env) == flow


def test_a_wrong_flow_stops_start_up() -> None:
    with pytest.raises(ValueError, match="lens or normal"):
        file_flow({"UTINIX_FILE_FLOW": "ocr"})


def test_both_settings_are_shown_in_pulse() -> None:
    assert announce({"UTINIX_FILE_FLOW": "lens", **S3}) == ("lens", "seaweedfs")
    value = METRICS.registry.get_sample_value(
        "utinix_file_flow_info", {"flow": "lens", "store": "seaweedfs"}
    )
    assert value == 1
