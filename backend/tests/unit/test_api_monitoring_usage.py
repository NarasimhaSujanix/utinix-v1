"""Usage & adoption and Staff feedback on Vault's fake (AD-MO-01, #324)."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from utinix.api import monitoring_usage as m
from utinix.api.app import create_app
from utinix.keystone import Permission, Principal
from utinix.keystone.access import ROLE_PERMISSIONS
from utinix.vault.fakes import FakeMonitoringStore
from utinix.vault.ports import Caller, FeedbackReview, FeedbackTotals, UsageGroup, UsageTotals
from utinix_server.main import monitoring_from_env

ORG, USER = uuid.uuid4(), uuid.uuid4()
MIGRATION = Path(__file__).parents[2] / "migrations/versions/20261230_0035_monitoring_reads.py"
COMMENT = "Cited the 2023 tariff order"


async def _call(
    store: FakeMonitoringStore | None, role: str, method: str, path: str, **kwargs: Any
) -> httpx.Response:
    app = create_app(monitoring=store)
    app.state.dev_principal = Principal(
        user_id=str(USER), org_id=ORG, groups=frozenset(), roles=frozenset({role})
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def _review(**changes: Any) -> FeedbackReview:
    values: dict[str, Any] = {
        "message_id": uuid.uuid4(), "assistant": "Regulatory Library", "reason": "wrong_source",
        "comment": COMMENT, "person": "Asha Rao",
        "created_at": datetime.now(UTC) - timedelta(hours=3), "closed_at": None,
    }  # fmt: skip
    return FeedbackReview(**(values | changes))


async def test_usage_shows_counts_shares_and_the_change_on_the_period_before() -> None:
    today = datetime.now(m.IST).date().isoformat()
    store = FakeMonitoringStore(
        totals=UsageTotals(
            questions=164_000, people=6940, weekly_people=62, staff=100, up=91, down=9
        ),
        groups={
            "day": [UsageGroup(today, None, 12, 3, 0, 0)],
            "department": [
                UsageGroup("d1", "Billing", 200, 9, 0, 0),
                UsageGroup(None, None, 50, 2, 0, 0),
            ],
            "assistant": [UsageGroup("a1", "HR Policy", 40, 8, 3, 1)],
        },
    )
    response = await _call(store, "auditor", "GET", m.USAGE_PATH, params={"period": "Last 7 days"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [s["value"] for s in body["stats"]] == ["6,940", "1.6 lakh", "62%", "91%"]
    assert body["days"]["values"] == [0, 0, 0, 0, 0, 0, 12]
    assert [(d["label"], d["pct"]) for d in body["departments"]] == [
        ("Billing", 100.0),
        ("No department", 25.0),
    ]
    assert body["assistants"][0] == {
        "id": "a1", "name": "HR Policy", "questions": 40, "users": 8, "helpful": 75, "trend": 0,
    }  # fmt: skip


async def test_no_use_yet_shows_dashes_not_a_made_up_share() -> None:
    body = (await _call(FakeMonitoringStore(), "platform_admin", "GET", m.USAGE_PATH)).json()
    assert [s["value"] for s in body["stats"]] == ["0", "0", "—", "—"]
    assert len(body["days"]["values"]) == 30


def test_windows_are_whole_days_in_india() -> None:
    now = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)  # already 31 December in India
    assert m.window("Last 7 days", now)[0] == datetime(2026, 12, 25, tzinfo=m.IST)
    assert m.window("Last 30 days", now)[0] == datetime(2026, 12, 2, tzinfo=m.IST)
    assert m.window("This quarter", now)[0] == datetime(2026, 10, 1, tzinfo=m.IST)


async def test_usage_is_read_once_in_five_minutes_per_organisation() -> None:
    store = FakeMonitoringStore()
    app = create_app(monitoring=store)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for org in (ORG, ORG, uuid.uuid4()):
            app.state.dev_principal = Principal(
                user_id=str(USER), org_id=org, groups=frozenset(), roles=frozenset({"auditor"})
            )
            assert (await client.get(m.USAGE_PATH)).status_code == 200
    assert len(store.windows) == 10  # five reads for each of the two organisations


async def test_the_route_the_database_and_the_fake_agree_on_who_reads_usage() -> None:
    """A cached answer skips the database's role check, so the three lists must stay the same."""
    may = {r for r, held in ROLE_PERMISSIONS.items() if Permission.VIEW_DASHBOARDS in held}
    array = re.search(r"MAY_COUNT = \((.*?)\n\)", MIGRATION.read_text(encoding="utf-8"), re.S)
    assert array is not None
    assert set(re.findall(r"'(\w+)'", array[1])) == may
    store, now = FakeMonitoringStore(totals=UsageTotals(questions=1)), datetime.now(UTC)
    for role in [*ROLE_PERMISSIONS, "member"]:
        caller = Caller(org_id=ORG, user_id=USER, roles=frozenset({role}))
        assert ((await store.usage(caller, now, now)).questions == 1) == (role in may), role


@pytest.mark.parametrize("role", ["auditor", "budget_owner", "knowledge_owner", "security_admin"])
async def test_comments_are_only_for_those_who_edit_assistants(role: str) -> None:
    store = FakeMonitoringStore(reviews=[_review()])
    assert (await _call(store, role, "GET", m.USAGE_PATH)).status_code == 200
    refused = await _call(store, role, "GET", m.FEEDBACK_PATH)
    assert refused.status_code == 403
    path = m.ACTION_PATH.format(feedbackId=store.reviews[0].message_id)
    assert (await _call(store, role, "POST", path, json={"action": "close"})).status_code == 403


async def test_feedback_lists_reviews_and_logs_no_comment(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    done = _review(reason=None, comment=None, closed_at=datetime.now(UTC), assistant=None)
    store = FakeMonitoringStore(
        ratings=FeedbackTotals(up=3, down=1, median_close_seconds=1.4 * 86400),
        reviews=[_review(), done],
    )
    response = await _call(store, "platform_admin", "GET", m.FEEDBACK_PATH)
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert [s["value"] for s in body["stats"]] == ["75%", "4", "1", "1.4 days"]
    first, second = body["items"]
    assert (first["reason"], first["from"], first["when"], first["status"]) == (
        "Wrong source", "Asha Rao", "3h ago", "Open",
    )  # fmt: skip
    assert (second["assistant"], second["reason"], second["status"]) == (
        "General chat", "No reason given", "Closed",
    )  # fmt: skip
    assert COMMENT not in caplog.text
    assert "Asha" not in caplog.text


async def test_an_owner_closes_only_their_own_assistants_feedback() -> None:
    mine, other = _review(), _review()
    store = FakeMonitoringStore(reviews=[mine, other], owners={mine.message_id: USER})
    listed = (await _call(store, "assistant_owner", "GET", m.FEEDBACK_PATH)).json()
    assert [i["id"] for i in listed["items"]] == [str(mine.message_id)]
    for review, status in ((mine, 200), (other, 404)):
        path = m.ACTION_PATH.format(feedbackId=review.message_id)
        closed = await _call(store, "assistant_owner", "POST", path, json={"action": "close"})
        assert closed.status_code == status, closed.text


@pytest.mark.parametrize(
    ("feedback_id", "body"),
    [("nope", {"action": "close"}), (str(USER), {"action": "delete"}), (str(USER), {"x": 1})],
)
async def test_a_bad_action_is_refused(feedback_id: str, body: dict[str, Any]) -> None:
    path = m.ACTION_PATH.format(feedbackId=feedback_id)
    response = await _call(FakeMonitoringStore(), "platform_admin", "POST", path, json=body)
    assert (response.status_code, response.json()["code"]) == (400, "invalid_request")


async def test_an_unknown_period_is_refused() -> None:
    store = FakeMonitoringStore()
    response = await _call(store, "auditor", "GET", m.USAGE_PATH, params={"period": "Forever"})
    assert response.status_code == 400
    assert store.windows == []


@pytest.mark.parametrize("store", [None, FakeMonitoringStore(broken=True)])
async def test_no_store_or_an_outage_is_a_503(store: FakeMonitoringStore | None) -> None:
    close = m.ACTION_PATH.format(feedbackId=uuid.uuid4())
    for method, path, body in (
        ("GET", m.USAGE_PATH, None),
        ("GET", m.FEEDBACK_PATH, None),
        ("POST", close, {"action": "close"}),
    ):
        response = await _call(store, "platform_admin", method, path, json=body)
        assert (response.status_code, response.json()["code"]) == (503, "monitoring_unavailable")


def test_the_server_builds_the_store_only_with_a_database() -> None:
    assert monitoring_from_env({}) is None
    url = "postgresql+psycopg://u:p@127.0.0.1:1/x"
    assert monitoring_from_env({"UTINIX_DATABASE_URL": url}) is not None
