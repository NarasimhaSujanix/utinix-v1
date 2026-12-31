"""Starter questions and the scope line, by the caller's groups (#542)."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import httpx
import pytest

from utinix.api import suggestions as suggestions_module
from utinix.api.app import create_app
from utinix.api.dev_identity import Principal
from utinix.api.scope import scope_line
from utinix.api.suggestions import Starter

ORG = uuid4()


def _app(groups: frozenset[str] | None) -> httpx.ASGITransport:
    """An app whose ``dev_principal`` is set directly, bypassing ChatServices.

    The suggestions route only looks at the principal; the chat endpoint stays 503 since
    ``chat`` is left as ``None``. Setting ``state.dev_principal`` after ``create_app`` is the
    smallest fixture that exercises the route's auth path.
    """
    app = create_app(chat=None)
    app.state.dev_principal = None if groups is None else Principal("user-1", ORG, groups)
    return httpx.ASGITransport(app=app)


async def _get(groups: frozenset[str] | None) -> httpx.Response:
    async with httpx.AsyncClient(transport=_app(groups), base_url="http://test") as client:
        return await client.get("/api/v1/suggestions")


# --- scope-line formatter ---------------------------------------------------


def test_scope_line_names_the_users_own_groups_only() -> None:
    # The sentence uses the fixed slug order of ``_LABELS`` so two users in the same groups
    # read the same words; #542 names "HR and commercial documents" as a shape, not an order.
    assert scope_line(frozenset({"hr", "commercial"})) == (
        "Your access covers commercial and HR documents."
    )


def test_scope_line_joins_three_groups_with_oxford_comma() -> None:
    # Order follows the fixed slug map (commercial, finance, hr by that iteration), not the
    # input set, so two users in the same groups read the same sentence.
    assert scope_line(frozenset({"hr", "commercial", "finance"})) == (
        "Your access covers commercial, finance, and HR documents."
    )


def test_scope_line_is_stable_across_input_order() -> None:
    a = scope_line(frozenset({"hr", "commercial", "finance"}))
    b = scope_line(frozenset({"finance", "hr", "commercial"}))
    assert a == b


def test_scope_line_singular_still_says_documents() -> None:
    # Keeping one shape of sentence is simpler than pluralising on count; the issue's
    # example ("HR and commercial documents") also uses the plural.
    assert scope_line(frozenset({"hr"})) == "Your access covers HR documents."


def test_scope_line_is_empty_for_unrecognised_groups() -> None:
    assert scope_line(frozenset({"not-a-real-group"})) == ""
    assert scope_line(frozenset()) == ""


def test_scope_line_drops_unknown_slugs_rather_than_echoing() -> None:
    # I-5: nothing in the line names a document the caller cannot see; and nothing from
    # outside the known map leaks through verbatim.
    line = scope_line(frozenset({"hr", "x\ny; drop table"}))
    assert line == "Your access covers HR documents."


# --- route ------------------------------------------------------------------


async def test_suggestions_unauthenticated_returns_401() -> None:
    response = await _get(groups=None)
    assert response.status_code == 401


async def test_suggestions_returns_scope_line_and_hr_starters_for_hr() -> None:
    response = await _get(groups=frozenset({"hr"}))
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    # No cache: one user's response must not replay to another.
    assert response.headers.get("cache-control") == "no-store"
    ids = [s["id"] for s in body["starters"]]
    assert len(ids) == 5
    assert all(i.startswith("hr-") for i in ids)
    assert body["scope_line"] == "Your access covers HR documents."


def _tagged(id_: str) -> frozenset[str]:
    return next(s.groups for s in suggestions_module._STARTERS if s.id == id_)  # pyright: ignore[reportPrivateUsage] - the curated list under test


@pytest.mark.parametrize(
    "group",
    [
        "hr",
        "commercial",
        "billing",
        "finance",
        "procurement",
        "it",
        "safety",
        "field-staff",
        "meter-reading",
        "vigilance",
        "customer-care",
        "regulatory",
        "legal",
        "management",
        "approvers",
    ],
)
async def test_every_department_gets_only_its_own_starters(group: str) -> None:
    body = (await _get(groups=frozenset({"all-staff", group}))).json()
    ids = [s["id"] for s in body["starters"]]
    assert ids, f"{group} has no starters"
    assert all(group in _tagged(i) for i in ids)


async def test_no_starter_is_for_everyone() -> None:
    # Everyone is in all-staff, so a starter tagged with it would show on every department's page.
    body = (await _get(groups=frozenset({"all-staff"}))).json()
    assert body["starters"] == []
    assert all("all-staff" not in s.groups for s in suggestions_module._STARTERS)  # pyright: ignore[reportPrivateUsage] - the curated list under test


async def test_two_departments_take_turns() -> None:
    body = (await _get(groups=frozenset({"all-staff", "hr", "commercial"}))).json()
    ids = [s["id"] for s in body["starters"]]
    assert any(i.startswith("hr-") for i in ids)
    assert any(i.startswith("com-") for i in ids)
    assert len(ids) == len(set(ids)) == 5


async def test_suggestions_filter_hides_starters_for_other_groups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Stand in a curated list so the filter logic has something to decide on.
    starters = (
        Starter(id="hr-1", text="HR starter", groups=frozenset({"hr"})),
        Starter(id="field-1", text="Field starter", groups=frozenset({"field-staff"})),
        Starter(id="mixed", text="Either", groups=frozenset({"hr", "field-staff"})),
    )
    monkeypatch.setattr(suggestions_module, "_STARTERS", starters)
    response = await _get(groups=frozenset({"hr"}))
    assert response.status_code == 200
    ids = [s["id"] for s in response.json()["starters"]]
    assert ids == ["hr-1", "mixed"]


async def test_suggestions_caps_at_five_even_with_more_matches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    starters = tuple(
        Starter(id=f"s-{i}", text=f"starter {i}", groups=frozenset({"hr"})) for i in range(8)
    )
    monkeypatch.setattr(suggestions_module, "_STARTERS", starters)
    response = await _get(groups=frozenset({"hr"}))
    body = response.json()
    assert len(body["starters"]) == 5


async def test_suggestions_ignores_a_groups_query_on_the_url() -> None:
    # I-2: groups come from the session, never from the request.
    transport = _app(groups=frozenset({"hr"}))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/suggestions?groups=field-staff,safety")
    body = response.json()
    assert body["scope_line"] == "Your access covers HR documents."


async def test_suggestions_ignores_a_groups_body_on_the_url() -> None:
    # I-2: a body on GET is silently dropped; the response still reflects the session only.
    transport = _app(groups=frozenset({"hr"}))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.request(
            "GET",
            "/api/v1/suggestions",
            content=json.dumps({"groups": ["field-staff"]}),
            headers={"Content-Type": "application/json"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["scope_line"] == "Your access covers HR documents."
