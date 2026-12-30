"""The AI gateway admin routes against contracts/openapi/admin.yaml, the source of truth (#622)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import yaml
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from utinix.api import gateway_admin as g
from utinix.api.app import create_app
from utinix.conduit.config import GatewayConfig, general_route
from utinix.conduit.fakes import FakeDepartmentKeys, FakePolicy
from utinix.conduit.ports import GatewayOutcome, GatewayRequestRecord
from utinix.cortex.catalogue import load_catalogue
from utinix.keystone import Principal
from utinix.vault.fakes import FakeGatewayRequestReader, FakeGatewayRequestRepository
from utinix.vault.ports import GatewayRequestRow

REPO = Path(__file__).resolve().parents[3]
ADMIN = REPO / "contracts" / "openapi" / "admin.yaml"
PATHS = {
    "/admin/v1/gateway/routing": "GatewayRouting",
    "/admin/v1/gateway/policies": "GatewayPolicies",
    "/admin/v1/gateway/requests": "GatewayRequestPage",
    "/admin/v1/gateway/overview": "GatewayOverview",
    "/admin/v1/gateway/usage": "GatewayUsage",
    "/admin/v1/gateway/budgets": "GatewayBudgets",
    "/admin/v1/gateway/keys": "GatewayKeys",
}
DETAIL = "/admin/v1/gateway/requests/{request_id}"


def _spec() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))


def _errors(schema_name: str, body: object) -> list[str]:
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": _spec()["components"]}
    validator: Any = Draft202012Validator(schema)  # jsonschema's stubs leave iter_errors untyped
    return [error.message for error in validator.iter_errors(body)]


@pytest.mark.parametrize(
    ("schema_name", "model"),
    [
        ("GatewayRouting", g.GatewayRouting),
        ("GatewayProxy", g.GatewayProxy),
        ("GatewayAlias", g.GatewayAlias),
        ("GatewayPolicies", g.GatewayPolicies),
        ("GatewayLimitValues", g.GatewayLimitValues),
        ("LockedPolicy", g.LockedPolicy),
        ("GatewayRequestPage", g.GatewayRequestPage),
        ("GatewayRequestItem", g.GatewayRequestItem),
        ("GatewayOverview", g.GatewayOverview),
        ("OutcomeCount", g.OutcomeCount),
        ("AliasStats", g.AliasStats),
        ("GatewayUsage", g.GatewayUsage),
        ("UsageRow", g.UsageRow),
        ("GatewayBudgets", g.GatewayBudgets),
        ("GatewayBudgetRow", g.GatewayBudgetRow),
        ("GatewayKeys", g.GatewayKeys),
        ("GatewayKeyRow", g.GatewayKeyRow),
    ],
)
def test_every_hand_written_model_matches_the_contract_schema(
    schema_name: str, model: type[BaseModel]
) -> None:
    declared = _spec()["components"]["schemas"][schema_name]
    assert set(declared["properties"]) == set(model.model_fields), schema_name
    assert set(declared["required"]) == set(model.model_fields), schema_name


def test_the_gateway_paths_are_in_the_contract_and_read_only() -> None:
    paths = _spec()["paths"]
    for path in [*PATHS, DETAIL]:
        assert set(paths[path]) == {"get"}, path
        assert {"200", "401", "403", "503"} <= set(paths[path]["get"]["responses"]), path


def test_the_router_serves_exactly_the_contract_operations() -> None:
    routes = {
        (r.path, r.operation_id) for r in g.build_router(None).routes if isinstance(r, APIRoute)
    }
    declared = {(p, _spec()["paths"][p]["get"]["operationId"]) for p in [*PATHS, DETAIL]}
    assert routes == declared


def test_no_gateway_schema_carries_a_full_user_hash_or_text() -> None:
    schemas = _spec()["components"]["schemas"]
    for name in PATHS.values():
        props = set(schemas[name].get("properties", {}))
        assert not props & {"user_hmac", "user_id", "email", "name", "prompt", "text"}, name
    assert "user_hmac" not in schemas["GatewayRequestItem"]["properties"]


@pytest.mark.parametrize("path", [*PATHS, DETAIL])
async def test_every_answer_validates_against_its_schema(path: str) -> None:
    now = datetime.now(UTC)
    samples: list[tuple[int, str, GatewayOutcome]] = [
        (1, "reason", "ok"),
        (2, "claude", "overloaded"),
    ]
    rows: list[GatewayRequestRow] = [
        GatewayRequestRecord(
            request_id=uuid.uuid4(),
            started_at=now - timedelta(minutes=minutes),
            route="general",
            alias=alias,
            model=None if outcome != "ok" else "served",
            user_hmac="a1b2c3d4e5f6a7b8c9d0",
            department=None if minutes == 2 else "Billing",
            reserved_tokens=100,
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=50,
            first_token_ms=None if outcome != "ok" else 10,
            outcome=outcome,
        )
        for minutes, alias, outcome in samples
    ]
    log = FakeGatewayRequestRepository(rows=rows)
    deps = g.GatewayAdmin(
        config=GatewayConfig(
            hmac_key=b"k" * 32, route=general_route(external=True), external_models=True
        ),
        catalogue=load_catalogue(
            REPO / "deploy" / "cortex" / "catalogue.yaml", enforce_budget=False
        ),
        policy=FakePolicy.with_limits(),
        engine="litellm",
        proxy=g.ProxyPin(360, 0, cooldowns=False, background_health_checks=False),
        requests=FakeGatewayRequestReader(log),
        keys=FakeDepartmentKeys({("billing", False): "sk-test-billing"}),
    )
    app = create_app(gateway_admin=deps)
    app.state.dev_principal = Principal(
        user_id="admin",
        org_id=uuid.uuid4(),
        groups=frozenset(),
        roles=frozenset({"platform_admin"}),
    )
    transport = httpx.ASGITransport(app=app)
    url = path.replace("{request_id}", str(rows[0].request_id))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(url)
    assert response.status_code == 200, response.text
    assert _errors(PATHS.get(path, "GatewayRequestItem"), response.json()) == []


async def test_a_problem_answer_validates_against_problem() -> None:
    app = create_app(gateway_admin=None)
    app.state.dev_principal = Principal(
        user_id="admin",
        org_id=uuid.uuid4(),
        groups=frozenset(),
        roles=frozenset({"platform_admin"}),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/admin/v1/gateway/routing")
    assert response.status_code == 503
    assert _errors("Problem", response.json()) == []
