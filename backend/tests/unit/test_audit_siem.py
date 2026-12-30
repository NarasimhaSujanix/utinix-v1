"""SIEM shipping: CEF lines, syslog framing, and the ship loop's cursor rules, with fakes only."""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

import pytest

from utinix.audit.siem import (
    ShipConfig,
    SiemUnavailableError,
    cef_line,
    ship_once,
    syslog_frame,
)
from utinix.pulse import Metrics
from utinix.vault.fakes import FakeAuditFeed
from utinix.vault.ports import AuditOutcome, AuditRecord
from utinix_server import siem_shipper

AT = datetime(2026, 12, 24, 9, 30, 15, 123000, tzinfo=UTC)
CONFIG = ShipConfig(version="0.1.0", hostname="app-node-1", batch=2)


def record(
    org: UUID, seq: int, *, outcome: AuditOutcome = "success", user: bool = True
) -> AuditRecord:
    return AuditRecord(
        org_id=org,
        seq=seq,
        at=AT,
        actor_kind="user" if user else "system",
        actor_hmac="k3J9xQ2mT8vW1zYb" if user else None,
        action="chat.answer.answered",
        object_type="chat.message",
        object_id=f"m-{seq}",
        outcome=outcome,
        request_id=uuid.UUID(int=seq),
        details={"refusal_type": None, "a=b": "x\\y"},
        prev_hash="0" * 64,
        hash=f"{seq:064x}",
    )


class FakeSender:
    def __init__(self) -> None:
        self.frames: list[bytes] = []
        self.down = False

    async def send(self, frames: Sequence[bytes]) -> None:
        if self.down:
            raise SiemUnavailableError("unreachable")
        self.frames.extend(frames)

    async def close(self) -> None:
        return None


def seqs(frames: list[bytes]) -> list[bytes]:
    return [m.group(1) for f in frames if (m := re.search(rb"externalId=(\S+)", f))]


# ------------------------------------------------------------------------------------ format


def test_a_cef_line_has_the_header_and_the_chain_fields() -> None:
    org = uuid.uuid4()
    line = cef_line(record(org, 7), "0.1.0")
    assert line.startswith(
        "CEF:0|Sujanix|Utinix|0.1.0|chat.answer.answered|chat.answer.answered|3|"
    )
    assert f"externalId={org}:7" in line
    assert "cn1Label=seq cn1=7" in line
    assert f"cs4Label=hash cs4={7:064x}" in line
    assert "suser=k3J9xQ2mT8vW1zYb" in line
    assert f"rt={int(AT.timestamp() * 1000)}" in line


def test_extension_values_escape_equals_and_backslash() -> None:
    line = cef_line(record(uuid.uuid4(), 1), "0.1.0")
    # details JSON: {"a=b":"x\\y","refusal_type":null} with = and \ escaped for CEF
    assert 'cs6={"a\\=b":"x\\\\\\\\y","refusal_type":null}' in line


def test_header_pipes_are_escaped() -> None:
    line = cef_line(record(uuid.uuid4(), 1), "1|2")
    assert "|1\\|2|" in line


def test_a_system_event_has_no_user_field() -> None:
    line = cef_line(record(uuid.uuid4(), 1, user=False), "0.1.0")
    assert "suser=" not in line
    assert "flexString1=system" in line


@pytest.mark.parametrize(
    ("outcome", "pri", "severity"), [("success", 110, 3), ("denied", 108, 6), ("failure", 107, 7)]
)
def test_syslog_priority_and_cef_severity_follow_the_outcome(
    outcome: AuditOutcome, pri: int, severity: int
) -> None:
    frame = syslog_frame(record(uuid.uuid4(), 1, outcome=outcome), "0.1.0", "app-node-1")
    length, _, body = frame.partition(b" ")
    assert int(length) == len(body)  # RFC 5425 octet counting
    text = body.decode()
    assert text.startswith(f"<{pri}>1 2026-12-24T09:30:15.123Z app-node-1 utinix - audit - CEF:0|")
    assert f"|chat.answer.answered|{severity}|" in text


def test_a_hostname_with_spaces_is_made_safe() -> None:
    frame = syslog_frame(record(uuid.uuid4(), 1), "0.1.0", "app node 1")
    assert b" app_node_1 utinix " in frame


# ------------------------------------------------------------------------------------ ship loop


async def test_rows_go_out_in_seq_order_in_batches_and_the_cursor_follows() -> None:
    org = uuid.uuid4()
    feed = FakeAuditFeed(records=[record(org, s) for s in (3, 1, 2)])
    sender = FakeSender()
    metrics = Metrics()

    first = await ship_once(feed, sender, CONFIG, metrics=metrics)
    assert (first.sent, first.behind) == (2, 1)
    assert feed.sent[org] == 2
    second = await ship_once(feed, sender, CONFIG, metrics=metrics)
    assert (second.sent, second.behind) == (1, 0)
    assert seqs(sender.frames) == [f"{org}:{s}".encode() for s in (1, 2, 3)]
    assert metrics.siem_rows_sent._value.get() == 3  # pyright: ignore[reportPrivateUsage] - reading the counter
    assert metrics.siem_lag_rows._value.get() == 0  # pyright: ignore[reportPrivateUsage] - reading the gauge


async def test_every_org_is_shipped() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    feed = FakeAuditFeed(records=[record(a, 1), record(b, 1), record(b, 2)])
    sender = FakeSender()
    result = await ship_once(feed, sender, CONFIG, metrics=Metrics())
    assert result.sent == 3
    assert feed.sent == {a: 1, b: 2}


async def test_a_down_siem_leaves_the_cursor_and_records_the_failure() -> None:
    org = uuid.uuid4()
    feed = FakeAuditFeed(records=[record(org, 1), record(org, 2)])
    sender = FakeSender()
    sender.down = True
    metrics = Metrics()

    with pytest.raises(SiemUnavailableError):
        await ship_once(feed, sender, CONFIG, metrics=metrics)
    assert feed.sent[org] == 0
    assert feed.failures == [(org, "siem_unreachable")]
    assert metrics.siem_failures.labels("unreachable")._value.get() == 1  # pyright: ignore[reportPrivateUsage] - reading the counter
    assert metrics.siem_lag_rows._value.get() == 2  # pyright: ignore[reportPrivateUsage] - reading the gauge

    sender.down = False  # the SIEM is back: nothing was lost, it carries on from the cursor
    result = await ship_once(feed, sender, CONFIG, metrics=metrics)
    assert result.sent == 2
    assert seqs(sender.frames) == [f"{org}:1".encode(), f"{org}:2".encode()]


async def test_nothing_to_send_sends_nothing() -> None:
    org = uuid.uuid4()
    feed = FakeAuditFeed(records=[record(org, 1)], sent={org: 1})
    sender = FakeSender()
    result = await ship_once(feed, sender, CONFIG, metrics=Metrics())
    assert (result.sent, result.behind) == (0, 0)
    assert sender.frames == []


async def test_the_fake_cursor_only_moves_forward() -> None:
    org = uuid.uuid4()
    feed = FakeAuditFeed(sent={org: 5})
    with pytest.raises(ValueError, match="forward"):
        await feed.acknowledge(org, 4)


# ------------------------------------------------------------------------ rows retention removed


async def test_rows_retention_removed_are_not_counted_as_behind() -> None:
    org = uuid.uuid4()
    feed = FakeAuditFeed(heads={org: 9}, removed={org: 9})
    metrics = Metrics()
    result = await ship_once(feed, FakeSender(), CONFIG, metrics=metrics)
    assert (result.sent, result.behind) == (0, 0)
    assert feed.sent[org] == 9
    assert metrics.siem_lag_rows._value.get() == 0  # pyright: ignore[reportPrivateUsage] - reading the gauge


async def test_rows_missing_for_another_reason_stay_behind_and_the_loop_pauses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org = uuid.uuid4()
    feed = FakeAuditFeed(heads={org: 9})  # nothing readable, and retention removed nothing
    stop = asyncio.Event()
    pauses: list[float] = []

    async def pause(event: asyncio.Event, seconds: float) -> None:
        pauses.append(seconds)
        event.set()

    monkeypatch.setattr(siem_shipper, "_pause", pause)
    await asyncio.wait_for(
        siem_shipper.work(feed, FakeSender(), stop, hostname="app-node-1"), timeout=5
    )
    assert pauses == [siem_shipper.IDLE_SECONDS]
    assert feed.sent[org] == 0, "unsent evidence is never skipped"
