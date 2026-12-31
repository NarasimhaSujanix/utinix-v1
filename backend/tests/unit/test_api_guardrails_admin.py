"""The guardrails admin read routes (AD-SF-04, AD-SF-05, AD-SF-07) on Shield's own data.

Rows come from Shield's policy and masker, the preview from its masker and live patterns, the
topic rails from the chat path's Shield. Every number is made up (the policy's own examples).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from typing import Any

import httpx
import pytest

from utinix.api import guardrails_admin
from utinix.api.app import create_app
from utinix.keystone import Principal
from utinix.shield import api as shield
from utinix.shield.fakes import FakeClock, FakeDecisionSink
from utinix.shield.ports import IdentifierKind

PII, MASK, TOPICS = (f"/admin/v1/guardrails/{p}" for p in ("pii", "pii/actions/mask", "topics"))
SAMPLE = "Aadhaar 2341 2341 2346, mobile +91 98765 40219, please call back."
STAFF = shield.CustomPattern("staff", "STAFF_NO", r"\bEMP[0-9]{6}\b", should_match=("EMP123456",))
ROUTES = [(PII, None), (MASK, {"text": SAMPLE}), (TOPICS, None)]


def _who(*roles: str) -> Principal:
    return Principal(user_id="a-1", org_id=uuid.uuid4(), groups=frozenset(), roles=frozenset(roles))


async def _call(path: str, body: Any = None, who: Principal | None = None) -> httpx.Response:
    app = create_app()
    app.state.dev_principal = who
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await (client.get(path) if body is None else client.post(path, json=body))


async def _ok(path: str, body: Any = None) -> Any:
    response = await _call(path, body, _who("security_admin"))
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(("path", "body"), ROUTES)
async def test_signed_out_is_401_and_without_view_dashboards_is_403(path: str, body: Any) -> None:
    assert (await _call(path, body)).status_code == 401
    assert (await _call(path, body, _who())).status_code == 403
    for role in ("platform_admin", "security_admin", "auditor"):
        assert (await _call(path, body, _who(role))).status_code == 200


async def test_pii_rows_are_shields_one_per_identifier_kind() -> None:
    body = await _ok(PII)
    assert body["total"] == len(body["items"]) == len(IdentifierKind)
    want = [[str(r.kind), r.identifier, r.detection, r.prompts, r.answers, r.logs,
             r.example_after_masking, False] for r in shield.pii_rows()]  # fmt: skip
    assert [list(r.values()) for r in body["items"]] == want
    assert [r["id"] for r in body["items"]] == [str(k) for k in IdentifierKind]
    assert "2341 2341 2346" not in str(body)  # examples come masked (I-6)


async def test_live_custom_patterns_are_listed_and_mask(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shield, "live_patterns", lambda: shield.CustomPatternSet(1, (STAFF,)))
    last = (await _ok(PII))["items"][-1]
    assert (last["id"], last["identifier"], last["detection"]) == ("staff", "STAFF_NO", STAFF.regex)
    assert (last["custom"], last["inLogs"]) == (True, "Mask")
    found = [{"identifier": "STAFF_NO", "count": 1}]
    assert await _ok(MASK, {"text": "Ask EMP123456"}) == {
        "masked": "Ask [STAFF_NO]",
        "found": found,
    }


async def test_mask_hides_made_up_aadhaar_and_phone_numbers() -> None:
    body = await _ok(MASK, {"text": SAMPLE})
    assert "2341 2341" not in body["masked"]
    assert "98765" not in body["masked"]
    assert body["masked"].endswith("please call back.")
    assert {f["identifier"]: f["count"] for f in body["found"]} == {
        "Aadhaar number": 1,
        "Mobile number": 1,
    }
    plain = "When is the next holiday?"
    assert await _ok(MASK, {"text": plain}) == {"masked": plain, "found": []}


@pytest.mark.parametrize(
    "body",
    [{"text": "x" * (guardrails_admin.MAX_SAMPLE_CHARS + 1)}, {"text": 12}, {"text": "a", "b": 1},
     {}, ["text"]],
)  # fmt: skip
async def test_a_bad_or_over_long_sample_is_a_422_problem_without_the_text(body: Any) -> None:
    response = await _call(MASK, body, _who("security_admin"))
    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"
    assert "xxxx" not in response.text


async def test_the_mask_route_logs_neither_the_sample_nor_the_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    masked = (await _ok(MASK, {"text": SAMPLE}))["masked"]
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    for secret in ("2341 2341 2346", "98765 40219", "please call back", masked):
        assert secret not in logged


async def test_topics_are_the_four_assistants_rails() -> None:
    body = await _ok(TOPICS)
    rails = {r["id"]: r for r in body["items"]}
    assert body["total"] == 4
    assert list(rails) == [s.assistant_id for s in shield.TOPIC_RAIL_SEEDS]
    assert rails["hr_policy_assistant"]["assistant"] == "HR policy assistant"
    assert rails["safety_and_sop_search"]["assistant"] == "Safety and SOP search"
    bill = rails["bill_explainer"]
    assert bill["blocked"] == ["Waiving charges", "Promises about disconnection",
                               "Other consumers' bills"]  # fmt: skip
    assert bill["refusal"].startswith("I can explain this bill.")
    assert not any(r["pending"] for r in body["items"])


def test_topics_show_the_version_live_in_the_chat_paths_shield() -> None:
    engine = shield.Shield(shield.ShieldPorts(FakeDecisionSink(), FakeClock()))
    newer = replace(shield.TOPIC_RAIL_SEEDS[1], version=2, refusal={"en": "Ask the section."})
    assert engine.topic_rails.publish(newer) == []
    rails = {r.id: r for r in guardrails_admin.topics_view(engine).items}
    assert rails["bill_explainer"].refusal == "Ask the section."
    assert rails["code_assistant"].refusal.startswith("I can't help with credentials.")
