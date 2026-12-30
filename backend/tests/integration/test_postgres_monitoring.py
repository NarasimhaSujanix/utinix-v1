"""Usage totals and feedback review on real Postgres (AD-MO-01): counts for dashboards, comments
only for those who may review them, nothing across organisations (I-5)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import create_monitoring_store
from utinix.vault.ports import Caller, FeedbackTotals, MonitoringStore, UsageTotals

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
WEEK = (NOW - timedelta(days=7), NOW + timedelta(minutes=1))


@dataclass
class World:
    root: Engine
    store: MonitoringStore
    org: uuid.UUID
    owner: uuid.UUID
    assistant: uuid.UUID
    billing: uuid.UUID

    def who(self, *roles: str, user: uuid.UUID | None = None) -> Caller:
        return Caller(self.org, user or uuid.uuid4(), frozenset(roles))

    def person(self, name: str, department: uuid.UUID | None = None) -> uuid.UUID:
        user = uuid.uuid4()
        with self.root.begin() as c:
            c.execute(
                text("INSERT INTO identity.app_user (id, org_id, idp_subject, display_name, "
                     "department_id) VALUES (:i, :o, :s, :n, :d)"),
                {"i": user, "o": self.org, "s": str(user), "n": name, "d": department},
            )  # fmt: skip
        return user

    def answer(
        self, user: uuid.UUID, *, days_ago: int = 0, assistant: uuid.UUID | None = None,
        rating: str | None = None,
    ) -> uuid.UUID:  # fmt: skip
        """One question and its answer, rated or not; the answer's id."""
        at, chat, reply = NOW - timedelta(days=days_ago), uuid.uuid4(), uuid.uuid4()
        with self.root.begin() as c:
            p = {"o": self.org, "u": user, "c": chat, "a": assistant, "t": at, "r": reply}
            c.execute(text("INSERT INTO conversation.chat (id, org_id, user_id, assistant_id) "
                           "VALUES (:c, :o, :u, :a)"), p)  # fmt: skip
            c.execute(text("INSERT INTO conversation.message (org_id, chat_id, user_id, role, "
                           "text, created_at) VALUES (:o, :c, :u, 'user', 'q', :t)"),
                      p)  # fmt: skip
            c.execute(text("INSERT INTO conversation.message (id, org_id, chat_id, user_id, role, "
                           "status, created_at) VALUES (:r, :o, :c, :u, 'assistant', 'answered', "
                           ":t)"), p)  # fmt: skip
            if rating is not None:
                c.execute(text("INSERT INTO conversation.feedback (org_id, message_id, "
                               "message_created_at, user_id, rating, reason, comment, created_at) "
                               "VALUES (:o, :r, :t, :u, :v, 'too_long', 'masked note', :t)"),
                          p | {"v": rating})  # fmt: skip
        return reply


@pytest.fixture
def world(api_engine: AsyncEngine, migrated_engine: Engine) -> World:
    org, assistant, billing = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    w = World(
        migrated_engine, create_monitoring_store(api_engine), org, uuid.uuid4(), assistant, billing
    )
    with migrated_engine.begin() as c:
        c.execute(text("INSERT INTO identity.org (id, name, slug) VALUES (:o, 'Discom', :s)"),
                  {"o": org, "s": f"o-{org.hex[:12]}"})  # fmt: skip
        c.execute(text("INSERT INTO identity.department (id, org_id, code, name) "
                       "VALUES (:d, :o, 'BIL', 'Billing')"), {"d": billing, "o": org})  # fmt: skip
        c.execute(text("INSERT INTO assistant.assistant (id, org_id, slug, name, owner_user_id) "
                       "VALUES (:a, :o, 'hr-policy', 'HR Policy', :u)"),
                  {"a": assistant, "o": org, "u": w.owner})  # fmt: skip
    return w


async def test_totals_and_groups_count_questions_people_and_ratings(world: World) -> None:
    asha, ravi = world.person("Asha", world.billing), world.person("Ravi")
    world.person("Never asked")
    world.answer(asha, assistant=world.assistant, rating="up")
    world.answer(asha, days_ago=1, rating="down")
    world.answer(ravi)
    world.answer(ravi, days_ago=20)  # outside the window
    admin = world.who("platform_admin")
    assert await world.store.usage(admin, *WEEK) == UsageTotals(3, 2, 2, 3, 1, 1)
    assert await world.store.usage_by(admin, *WEEK, "department") == []  # two people in all
    assistants = await world.store.usage_by(admin, *WEEK, "assistant")
    assert {(g.name, g.questions, g.up) for g in assistants} == {("HR Policy", 1, 1), (None, 2, 0)}
    days = await world.store.usage_by(admin, *WEEK, "day")
    assert [d.questions for d in days] == [1, 2]
    assert [d.key for d in days] == sorted(str(d.key) for d in days)


DEPARTMENTS: list[tuple[dict[str | None, int], set[tuple[str | None, int]]]] = [
    # At 5 a department stands alone, and so does the row for no department.
    ({"Billing": 5, None: 6}, {("Billing", 5), (None, 6)}),
    # One small department would be the total minus the rest: the next smallest joins it.
    ({"Billing": 1, "HR": 6, None: 7}, {("Other departments", 7), (None, 7)}),
    # Small ones that reach 5 together leave the others alone.
    ({"Billing": 4, "HR": 3, None: 5}, {("Other departments", 7), (None, 5)}),
    ({"Billing": 1, "HR": 6}, {("Other departments", 7)}),
    ({"Billing": 1, "HR": 2}, set()),
]


@pytest.mark.parametrize(("people", "shown"), DEPARTMENTS)
async def test_a_small_department_is_never_shown_or_left_to_subtraction(
    world: World, people: dict[str | None, int], shown: set[tuple[str | None, int]]
) -> None:
    hr = uuid.uuid4()
    with world.root.begin() as c:
        c.execute(text("INSERT INTO identity.department (id, org_id, code, name) "
                       "VALUES (:d, :o, 'HR', 'HR')"), {"d": hr, "o": world.org})  # fmt: skip
    ids = {"Billing": world.billing, "HR": hr, None: None}
    for name, count in people.items():
        for i in range(count):
            world.answer(world.person(f"P{i}", ids[name]), rating="up")
    rows = await world.store.usage_by(world.who("auditor"), *WEEK, "department")
    assert {(g.name, g.people) for g in rows} == shown
    assert all(g.questions == g.people == g.up for g in rows)


async def test_a_member_or_another_organisation_sees_nothing(world: World) -> None:
    world.answer(world.person("Asha"), rating="down")
    stranger = Caller(uuid.uuid4(), uuid.uuid4(), frozenset({"platform_admin"}))
    for caller in (world.who(), stranger):
        assert await world.store.usage(caller, *WEEK) == UsageTotals()
        assert await world.store.usage_by(caller, *WEEK, "day") == []
        assert await world.store.feedback(caller, WEEK[0]) == (FeedbackTotals(), [])


async def test_only_the_assistants_owner_or_a_platform_admin_reviews_its_feedback(
    world: World,
) -> None:
    asha = world.person("Asha")
    about = world.answer(asha, assistant=world.assistant, rating="down")
    general = world.answer(asha, rating="down")
    _, mine = await world.store.feedback(world.who("assistant_owner", user=world.owner), WEEK[0])
    assert [(r.message_id, r.assistant, r.person) for r in mine] == [(about, "HR Policy", "Asha")]
    _, all_of_them = await world.store.feedback(world.who("platform_admin"), WEEK[0])
    assert {r.message_id for r in all_of_them} == {about, general}
    for roles in (("assistant_owner",), ("auditor",), ("budget_owner",)):  # not this owner
        assert await world.store.feedback(world.who(*roles), WEEK[0]) == (FeedbackTotals(), [])
        assert not await world.store.close_feedback(world.who(*roles), about)


async def test_a_review_closes_once_and_a_new_rating_opens_it_again(
    world: World, api_engine: AsyncEngine
) -> None:
    asha, admin = world.person("Asha"), world.who("platform_admin")
    message = world.answer(asha, days_ago=2, rating="down")
    assert await world.store.close_feedback(admin, message)
    assert await world.store.close_feedback(admin, message)
    totals, reviews = await world.store.feedback(admin, WEEK[0])
    assert (totals.open, reviews[0].closed_at is not None) == (0, True)
    assert totals.median_close_seconds == pytest.approx(2 * 86400, abs=120)
    with world.root.connect() as c:
        payloads = c.execute(
            text("SELECT payload FROM ops.outbox WHERE org_id = :o"), {"o": world.org}
        ).scalars().all()  # fmt: skip
    assert payloads == [{"message_id": str(message), "actor_id": str(admin.user_id)}]
    async with api_engine.begin() as conn:  # the person changes their mind, as the chat does it
        await conn.execute(text("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
                           {"o": world.org, "u": asha})  # fmt: skip
        await conn.execute(text("UPDATE conversation.feedback SET reason = 'not_accurate'"))
    totals, _ = await world.store.feedback(admin, WEEK[0])
    assert totals.open == 1


async def test_the_person_cannot_close_their_own_review_directly(
    world: World, api_engine: AsyncEngine
) -> None:
    asha = world.person("Asha")
    world.answer(asha, rating="down")
    async with api_engine.connect() as conn:
        await conn.execute(text("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
                           {"o": world.org, "u": asha})  # fmt: skip
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("UPDATE conversation.feedback SET closed_at = now()"))


async def test_the_functions_role_cannot_read_what_people_wrote(world: World) -> None:
    with world.root.connect() as c:
        c.execute(text("SET LOCAL ROLE utinix_monitor_guard"))
        with pytest.raises(DBAPIError, match="permission denied"):
            c.execute(text("SELECT text FROM conversation.message"))
