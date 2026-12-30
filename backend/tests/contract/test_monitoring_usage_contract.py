"""The usage and feedback routes against contracts/openapi/admin.yaml, the source of truth."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import yaml
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from utinix.api import monitoring_usage as m
from utinix.api.app import create_app
from utinix.keystone import Principal
from utinix.vault.fakes import FakeMonitoringStore
from utinix.vault.ports import FeedbackReview, UsageGroup

ADMIN = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "admin.yaml"
PATHS = (m.USAGE_PATH, m.FEEDBACK_PATH, m.ACTION_PATH)
MODELS: tuple[type[BaseModel], ...] = (
    m.MonitoringStat, m.UsageSeries, m.UsageBar, m.AssistantUsage, m.UsageView, m.FeedbackItem,
    m.FeedbackView, m.FeedbackAction, m.FeedbackActionResult,
)  # fmt: skip


def _spec() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))


@pytest.mark.parametrize("model", MODELS)
def test_every_model_matches_the_contract_schema(model: type[BaseModel]) -> None:
    declared = _spec()["components"]["schemas"][model.__name__]
    fields = {f.serialization_alias or name for name, f in model.model_fields.items()}
    assert set(declared["properties"]) == set(declared["required"]) == fields


def test_the_router_serves_exactly_the_contract_operations() -> None:
    paths = _spec()["paths"]
    declared = {(p, v.upper(), op["operationId"]) for p in PATHS for v, op in paths[p].items()}
    routes = {
        (r.path, method, r.operation_id)
        for r in m.build_router(None).routes
        if isinstance(r, APIRoute)
        for method in r.methods or ()
    }
    assert routes == declared
    for path in PATHS:
        for operation in paths[path].values():
            assert {"401", "403", "503"} <= set(operation["responses"]), path
    assert tuple(paths[m.USAGE_PATH]["get"]["parameters"][0]["schema"]["enum"]) == m.PERIODS


async def test_every_answer_validates_against_its_schema() -> None:
    review = FeedbackReview(uuid.uuid4(), None, None, None, None, datetime.now(UTC), None)
    store = FakeMonitoringStore(
        groups={
            "department": [UsageGroup(None, None, 5, 1, 0, 0)],
            "assistant": [UsageGroup(None, None, 5, 1, 0, 0)],
        },
        reviews=[review],
    )
    app = create_app(monitoring=store)
    app.state.dev_principal = Principal(
        user_id="dev", org_id=uuid.uuid4(), groups=frozenset(), roles=frozenset({"platform_admin"})
    )
    transport = httpx.ASGITransport(app=app)
    components = _spec()["components"]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        close = m.ACTION_PATH.format(feedbackId=review.message_id)
        for schema, response in (
            ("UsageView", await client.get(m.USAGE_PATH)),
            ("FeedbackView", await client.get(m.FEEDBACK_PATH)),
            ("FeedbackActionResult", await client.post(close, json={"action": "close"})),
        ):
            assert response.status_code == 200, response.text
            validator: Any = Draft202012Validator(
                {"$ref": f"#/components/schemas/{schema}", "components": components}
            )
            assert [e.message for e in validator.iter_errors(response.json())] == []
