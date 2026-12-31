"""The guardrails admin routes against contracts/openapi/admin.yaml, the source of truth."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import yaml
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from utinix.api import guardrails_admin as g
from utinix.api.app import create_app
from utinix.keystone import Principal

ADMIN = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "admin.yaml"
SPEC = cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))
PII, MASK, TOPICS = (f"/admin/v1/guardrails/{p}" for p in ("pii", "pii/actions/mask", "topics"))
CALLS = [(PII, None, "PiiRowList"), (TOPICS, None, "TopicRailList"),
         (MASK, {"text": "Call +91 98765 40219"}, "PiiMaskResult"),
         (MASK, {"text": "x" * (g.MAX_SAMPLE_CHARS + 1)}, "Problem")]  # fmt: skip
MODELS = [g.PiiRow, g.PiiRowList, g.PiiMaskRequest, g.PiiMaskFound, g.PiiMaskResult, g.TopicRail,
          g.TopicRailList]  # fmt: skip


@pytest.mark.parametrize("model", MODELS)
def test_every_hand_written_model_matches_the_contract_schema(model: type[BaseModel]) -> None:
    declared = SPEC["components"]["schemas"][model.__name__]
    assert set(declared["properties"]) == set(declared["required"]) == set(model.model_fields)


def test_the_router_serves_exactly_the_contract_operations_and_no_writes() -> None:
    paths = SPEC["paths"]
    served = {
        (r.path, m.lower(), r.operation_id)
        for r in g.build_router(None).routes
        if isinstance(r, APIRoute)
        for m in r.methods or ()
    }
    declared = {(p, m, op["operationId"]) for p in paths if "/guardrails/" in p
                for m, op in paths[p].items()}  # fmt: skip
    assert served == declared == {(PII, "get", "listPii"), (MASK, "post", "maskSample"),
                                  (TOPICS, "get", "listTopicRails")}  # fmt: skip
    for path, method, _ in declared:
        assert {"200", "401", "403"} <= set(paths[path][method]["responses"]), path
    assert paths[MASK]["post"]["responses"]["422"]
    limit = SPEC["components"]["schemas"]["PiiMaskRequest"]["properties"]["text"]["maxLength"]
    assert limit == g.MAX_SAMPLE_CHARS


@pytest.mark.parametrize(("path", "body", "schema_name"), CALLS)
async def test_every_answer_validates_against_its_schema(
    path: str, body: object, schema_name: str
) -> None:
    app = create_app()
    app.state.dev_principal = Principal(
        user_id="admin", org_id=uuid.uuid4(), groups=frozenset(), roles=frozenset({"auditor"})
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await (client.get(path) if body is None else client.post(path, json=body))
    assert response.status_code == (422 if schema_name == "Problem" else 200), response.text
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": SPEC["components"]}
    validator: Any = Draft202012Validator(schema)  # jsonschema's stubs leave iter_errors untyped
    assert [e.message for e in validator.iter_errors(response.json())] == []
