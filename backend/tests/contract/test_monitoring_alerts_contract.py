"""The alerts routes against contracts/openapi/admin.yaml, the source of truth."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from utinix.api import monitoring_alerts as m
from utinix.pulse.alerts import AlertState, CurrentAlert, LoadedRule

ADMIN = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "admin.yaml"
PATHS = (m.ALERTS_PATH, m.ACKNOWLEDGE_PATH)


def _spec() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))


@pytest.mark.parametrize("model", [m.AlertRow, m.AlertRule, m.AlertsView, m.AlertAcknowledged])
def test_every_model_matches_the_contract_schema(model: type[BaseModel]) -> None:
    declared = _spec()["components"]["schemas"][model.__name__]
    assert set(declared["properties"]) == set(declared["required"]) == set(model.model_fields)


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


def test_a_full_page_validates_against_its_schema() -> None:
    now = datetime.now(UTC)
    state = AlertState(
        [CurrentAlert("a" * 16, "ApiDown", "critical", "down", now, None)],
        watchdog=False,
        rules=[LoadedRule("ApiDown", "critical", "down", "up == 0", 120)],
        emails=False,
    )
    validator: Any = Draft202012Validator(
        {"$ref": "#/components/schemas/AlertsView", "components": _spec()["components"]}
    )
    body = m.alerts_view(state, now).model_dump(mode="json", by_alias=True)
    assert [e.message for e in validator.iter_errors(body)] == []
