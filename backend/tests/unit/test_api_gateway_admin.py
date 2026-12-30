"""The AI gateway admin routes (#622) on fakes: routes, policies, request log, overview, usage.

The data comes from Conduit's configuration, the real Cortex catalogue, a fake Policy and Vault's
fake request log, which shows rows only to the roles the table's row-level security allows.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from utinix.api.app import create_app
from utinix.api.gateway_admin import USER_REF_CHARS, GatewayAdmin, ProxyPin, month_start
from utinix.conduit.config import GatewayConfig, general_route
from utinix.conduit.fakes import FakeDepartmentKeys, FakePolicy
from utinix.conduit.ports import GatewayRequestRecord
from utinix.cortex.catalogue import Catalogue, Price, load_catalogue
from utinix.keystone import Principal
from utinix.vault.fakes import FakeGatewayRequestReader, FakeGatewayRequestRepository
from utinix.vault.ports import GatewayRequestRow

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = REPO / "deploy" / "cortex" / "catalogue.yaml"
ORG = uuid.uuid4()
NOW = datetime.now(UTC)
HMAC = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"


def _who(*roles: str) -> Principal:
    return Principal(user_id="admin-1", org_id=ORG, groups=frozenset(), roles=frozenset(roles))


def _catalogue(*, priced: bool = False) -> Catalogue:
    cat = load_catalogue(CATALOGUE, enforce_budget=False)
    if not priced:
        return cat
    servers = {
        name: server.model_copy(update={"price": Price(input_per_mtok=10, output_per_mtok=40)})
        for name, server in cat.servers.items()
    }
    return cat.model_copy(update={"servers": servers})


def _row(minutes_ago: int, **changes: Any) -> GatewayRequestRecord:
    values: dict[str, Any] = {
        "request_id": uuid.uuid4(),
        "started_at": NOW - timedelta(minutes=minutes_ago),
        "route": "general",
        "alias": "reason",
        "model": "served-reason",
        "user_hmac": HMAC,
        "department": "Billing",
        "reserved_tokens": 2048,
        "prompt_tokens": 1000,
        "completion_tokens": 500,
        "latency_ms": 1200,
        "first_token_ms": 200,
        "outcome": "ok",
    }
    values.update(changes)
    return GatewayRequestRecord(**values)


def _deps(  # noqa: PLR0913 - one knob per test situation
    rows: list[GatewayRequestRecord] | None = None,
    *,
    claude: bool = False,
    engine: str = "vllm",
    priced: bool = False,
    policy: FakePolicy | None = None,
    broken: bool = False,
    keys: FakeDepartmentKeys | None = None,
) -> GatewayAdmin:
    log = FakeGatewayRequestRepository(rows=list[GatewayRequestRow](rows or []))
    return GatewayAdmin(
        config=GatewayConfig(
            hmac_key=b"k" * 32, route=general_route(external=claude), external_models=claude
        ),
        catalogue=_catalogue(priced=priced),
        policy=policy or FakePolicy.with_limits(),
        engine="litellm" if engine == "litellm" else "vllm",
        proxy=ProxyPin(360, 0, cooldowns=False, background_health_checks=False)
        if engine == "litellm"
        else None,
        requests=FakeGatewayRequestReader(log, broken=broken),
        keys=keys,
    )


async def _get(
    path: str,
    deps: GatewayAdmin | None,
    who: Principal | None = None,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    app = create_app(gateway_admin=deps)
    app.state.dev_principal = who or _who("platform_admin")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path, params=params)


# ---- routing ---------------------------------------------------------------------------------


async def test_routing_lists_our_aliases_and_no_claude_while_it_is_off() -> None:
    body = (await _get("/admin/v1/gateway/routing", _deps())).json()
    assert body["route"] == "general"
    assert body["engine"] == "vllm"
    assert body["proxy"] is None
    assert body["claude_enabled"] is False
    assert body["max_concurrent"] == 32
    aliases = {a["alias"]: a for a in body["aliases"]}
    assert "claude" not in aliases
    assert set(aliases) >= {"reason", "swift"}
    assert aliases["reason"]["provider"] == "ours"
    assert aliases["reason"]["counted_as_question"] is True
    assert aliases["swift"]["counted_as_question"] is False
    assert aliases["reason"]["max_concurrent"] is None


async def test_routing_shows_claude_haiku_with_its_cap_and_the_pinned_proxy_when_on() -> None:
    body = (await _get("/admin/v1/gateway/routing", _deps(claude=True, engine="litellm"))).json()
    claude = next(a for a in body["aliases"] if a["alias"] == "claude")
    assert claude["provider"] == "anthropic"
    assert claude["outside"] is True
    assert claude["model"].startswith("claude-haiku")
    assert claude["max_concurrent"] == 8
    assert body["claude_enabled"] is True
    assert body["proxy"] == {
        "timeout_s": 360,
        "retries": 0,
        "cooldowns": False,
        "background_health_checks": False,
    }


# ---- policies --------------------------------------------------------------------------------


async def test_policies_show_the_limits_conduit_enforces() -> None:
    policy = FakePolicy.with_limits(user_tpm=200_000, user_burst=150_000, user_rpm=30)
    body = (await _get("/admin/v1/gateway/policies", _deps(policy=policy))).json()
    assert body["limits"] == {
        "user_questions_per_minute": 30,
        "user_tokens_per_minute": 200_000,
        "user_burst_tokens": 150_000,
        "department_tokens_per_minute": 1_000_000,
        "department_burst_tokens": 1_000_000,
    }
    assert body["request_log_retention_days"] == 180
    assert body["stores_prompt_text"] is False
    assert body["outside_models"] == []
    assert body["monthly_budgets_enabled"] is False
    assert {p["key"] for p in body["locked"]} >= {"outside_models", "request_log_retention"}


async def test_policies_name_claude_haiku_as_the_only_outside_model_when_on() -> None:
    body = (await _get("/admin/v1/gateway/policies", _deps(claude=True))).json()
    assert len(body["outside_models"]) == 1
    assert body["outside_models"][0].startswith("claude-haiku")


async def test_a_policy_outage_is_a_503_problem() -> None:
    response = await _get("/admin/v1/gateway/policies", _deps(policy=FakePolicy(broken=True)))
    assert response.status_code == 503
    assert response.json()["code"] == "gateway_data_unavailable"


async def test_a_policy_store_that_never_answers_is_a_503_not_a_hang() -> None:
    deps = _deps(policy=FakePolicy(hang=True))
    fast = replace(deps, config=replace(deps.config, policy_timeout_s=0.05))
    response = await _get("/admin/v1/gateway/policies", fast)
    assert response.status_code == 503


# ---- request log -----------------------------------------------------------------------------


async def test_the_request_log_is_newest_first_with_a_short_pseudonym_and_no_hmac() -> None:
    rows = [_row(30), _row(5, alias="swift", outcome="rate_limited", model=None)]
    response = await _get("/admin/v1/gateway/requests", _deps(rows))
    assert response.status_code == 200
    items = response.json()["items"]
    assert [i["alias"] for i in items] == ["swift", "reason"]
    assert items[0]["outcome"] == "rate_limited"
    assert items[0]["user_ref"] == HMAC[:USER_REF_CHARS]
    assert HMAC not in response.text  # the full keyed hash never leaves (I-1)
    assert items[1]["cost_inr"] is None  # no price in the catalogue yet


async def test_a_row_costs_tokens_times_the_catalogue_price() -> None:
    items = (await _get("/admin/v1/gateway/requests", _deps([_row(1)], priced=True))).json()[
        "items"
    ]
    assert items[0]["cost_inr"] == pytest.approx((1000 * 10 + 500 * 40) / 1_000_000, abs=0.01)


async def test_the_request_log_pages_with_its_cursor() -> None:
    deps = _deps([_row(m) for m in range(1, 6)])
    first = (await _get("/admin/v1/gateway/requests", deps, params={"limit": 3})).json()
    assert len(first["items"]) == 3
    assert first["next_cursor"] is not None
    rest = (
        await _get(
            "/admin/v1/gateway/requests",
            deps,
            params={"limit": 3, "cursor": first["next_cursor"]},
        )
    ).json()
    assert len(rest["items"]) == 2
    assert rest["next_cursor"] is None
    seen = {i["request_id"] for i in first["items"]} | {i["request_id"] for i in rest["items"]}
    assert len(seen) == 5


async def test_the_request_log_filters_by_outcome_alias_and_department() -> None:
    rows = [_row(1), _row(2, outcome="overloaded", alias="claude"), _row(3, department="HR")]
    deps = _deps(rows)
    busy = (await _get("/admin/v1/gateway/requests", deps, params={"outcome": "overloaded"})).json()
    assert [i["alias"] for i in busy["items"]] == ["claude"]
    hr = (await _get("/admin/v1/gateway/requests", deps, params={"department": "HR"})).json()
    assert len(hr["items"]) == 1


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"cursor": "not-a-cursor"}, "invalid_cursor"),
        ({"outcome": "maybe"}, "invalid_outcome"),
        ({"since": "2026-12-10T00:00:00Z", "until": "2026-12-09T00:00:00Z"}, "invalid_window"),
        ({"since": "2026-10-01T00:00:00Z", "until": "2026-12-09T00:00:00Z"}, "invalid_window"),
    ],
)
async def test_a_wrong_filter_is_a_400_problem(params: dict[str, str], code: str) -> None:
    response = await _get("/admin/v1/gateway/requests", _deps(), params=params)
    assert response.status_code == 400
    assert response.json()["code"] == code


async def test_a_role_the_log_is_not_shown_to_gets_an_empty_page_not_an_error() -> None:
    # security_admin may view dashboards, but the request log's row-level security excludes it.
    response = await _get("/admin/v1/gateway/requests", _deps([_row(1)]), _who("security_admin"))
    assert response.status_code == 200
    assert response.json()["items"] == []


async def test_an_auditor_reads_the_log() -> None:
    response = await _get("/admin/v1/gateway/requests", _deps([_row(1)]), _who("auditor"))
    assert len(response.json()["items"]) == 1


async def test_a_member_without_the_permission_is_forbidden() -> None:
    response = await _get("/admin/v1/gateway/requests", _deps([_row(1)]), _who())
    assert response.status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/admin/v1/gateway/routing",
        "/admin/v1/gateway/policies",
        "/admin/v1/gateway/requests",
        "/admin/v1/gateway/overview",
        "/admin/v1/gateway/usage",
        "/admin/v1/gateway/budgets",
        "/admin/v1/gateway/keys",
        f"/admin/v1/gateway/requests/{uuid.uuid4()}",
    ],
)
async def test_every_route_answers_503_without_its_data(path: str) -> None:
    response = await _get(path, None)
    assert response.status_code == 503
    assert response.json()["code"] == "gateway_data_unavailable"


async def test_a_request_log_outage_is_a_503_problem() -> None:
    response = await _get("/admin/v1/gateway/requests", _deps([_row(1)], broken=True))
    assert response.status_code == 503


async def test_one_request_reads_by_its_id_with_cost_and_no_hmac() -> None:
    wanted = _row(2, alias="swift", outcome="timeout", model=None)
    response = await _get(
        f"/admin/v1/gateway/requests/{wanted.request_id}", _deps([_row(1), wanted], priced=True)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["request_id"] == str(wanted.request_id)
    assert (body["alias"], body["outcome"], body["model"]) == ("swift", "timeout", None)
    assert body["user_ref"] == HMAC[:USER_REF_CHARS]
    assert HMAC not in response.text  # the full keyed hash never leaves (I-1)


async def test_a_missing_request_and_one_the_caller_may_not_see_are_the_same_404() -> None:
    row = _row(1)
    missing = await _get(f"/admin/v1/gateway/requests/{uuid.uuid4()}", _deps([row]))
    hidden = await _get(
        f"/admin/v1/gateway/requests/{row.request_id}", _deps([row]), _who("security_admin")
    )
    assert missing.status_code == hidden.status_code == 404
    assert missing.json()["code"] == hidden.json()["code"] == "request_not_found"


async def test_a_request_id_that_is_not_a_uuid_is_a_422() -> None:
    response = await _get("/admin/v1/gateway/requests/not-a-uuid", _deps())
    assert response.status_code == 422


async def test_one_request_during_a_log_outage_is_a_503() -> None:
    row = _row(1)
    response = await _get(f"/admin/v1/gateway/requests/{row.request_id}", _deps([row], broken=True))
    assert response.status_code == 503


# ---- overview and usage ----------------------------------------------------------------------


async def test_the_overview_splits_refused_failed_and_outside_requests() -> None:
    rows = [
        _row(1),
        _row(2, latency_ms=3000),
        _row(3, outcome="rate_limited", prompt_tokens=0, completion_tokens=0),
        _row(4, outcome="timeout", completion_tokens=0),
        _row(5, alias="claude", model="claude-haiku-5-5"),
    ]
    body = (await _get("/admin/v1/gateway/overview", _deps(rows, claude=True))).json()
    assert body["requests"] == 5
    assert body["refused"] == 1
    assert body["failed"] == 1
    assert body["outside_requests"] == 1
    assert {o["outcome"]: o["requests"] for o in body["by_outcome"]} == {
        "ok": 3,
        "rate_limited": 1,
        "timeout": 1,
    }
    reason = next(a for a in body["by_alias"] if a["alias"] == "reason")
    assert reason["requests"] == 4
    assert reason["p95_latency_ms"] == 3000


async def test_usage_by_department_adds_up_tokens_and_rupees() -> None:
    rows = [_row(1), _row(2, department="HR"), _row(3, department="HR", alias="swift")]
    body = (
        await _get(
            "/admin/v1/gateway/usage", _deps(rows, priced=True), params={"group_by": "department"}
        )
    ).json()
    by = {r["key"]: r for r in body["rows"]}
    assert by["HR"]["requests"] == 2
    assert by["HR"]["prompt_tokens"] == 2000
    assert body["priced"] is True
    assert body["total"]["requests"] == 3
    assert body["total"]["cost_inr"] == pytest.approx(3 * 0.03, abs=0.01)


async def test_usage_without_prices_says_so_and_gives_no_rupees() -> None:
    body = (await _get("/admin/v1/gateway/usage", _deps([_row(1)]))).json()
    assert body["priced"] is False
    assert body["total"]["cost_inr"] is None


async def test_usage_by_day_uses_india_time() -> None:
    late = datetime(2026, 12, 28, 19, 0, tzinfo=UTC)  # 00:30 on 29 Dec in India
    rows = [_row(0, started_at=late)]
    body = (
        await _get(
            "/admin/v1/gateway/usage",
            _deps(rows),
            params={
                "group_by": "day",
                "since": "2026-12-28T00:00:00Z",
                "until": "2026-12-29T12:00:00Z",
            },
        )
    ).json()
    assert [r["key"] for r in body["rows"]] == ["2026-12-29"]


async def test_usage_by_hour_uses_india_time() -> None:
    late = datetime(2026, 12, 28, 19, 10, tzinfo=UTC)  # 00:40 on 29 Dec in India
    body = (
        await _get(
            "/admin/v1/gateway/usage",
            _deps([_row(0, started_at=late), _row(0, started_at=late + timedelta(minutes=5))]),
            params={
                "group_by": "hour",
                "since": "2026-12-28T00:00:00Z",
                "until": "2026-12-29T00:00:00Z",
            },
        )
    ).json()
    assert [(r["key"], r["requests"]) for r in body["rows"]] == [("2026-12-29T00", 2)]


# ---- budgets and keys ------------------------------------------------------------------------


def test_a_budget_month_starts_on_the_first_in_india() -> None:
    assert month_start(datetime(2027, 1, 31, 20, 0, tzinfo=UTC)).isoformat() == (
        "2027-02-01T00:00:00+05:30"  # 01:30 on 1 Feb in India is February already
    )


async def test_budgets_show_this_months_spend_per_department_and_no_invented_limit() -> None:
    rows = [_row(1), _row(2, department="HR"), _row(3, department="HR", alias="swift")]
    body = (await _get("/admin/v1/gateway/budgets", _deps(rows, priced=True))).json()
    by = {r["department"]: r for r in body["rows"]}
    assert by["HR"]["requests"] == 2
    assert by["HR"]["cost_inr"] == pytest.approx(2 * 0.03, abs=0.01)
    assert {r["limit_inr"] for r in body["rows"]} == {None}  # no monthly limit is set yet
    assert {r["used_pct"] for r in body["rows"]} == {None}
    assert body["enabled"] is False
    assert body["total"]["requests"] == 3
    assert body["since"] == month_start(NOW).isoformat()


async def test_budgets_leave_out_last_months_requests() -> None:
    old = month_start(NOW) - timedelta(minutes=1)
    body = (
        await _get("/admin/v1/gateway/budgets", _deps([_row(1), _row(0, started_at=old)]))
    ).json()
    assert body["total"]["requests"] == 1


async def test_keys_say_which_department_has_which_key_and_never_the_key() -> None:
    keys = FakeDepartmentKeys(
        {
            ("billing", False): "sk-billing-ours",
            ("billing", True): "sk-billing-claude",
            ("hr", False): "sk-hr",
        }
    )
    rows = [_row(5), _row(1), _row(2, department="Stores")]
    response = await _get("/admin/v1/gateway/keys", _deps(rows, keys=keys, claude=True))
    body = response.json()
    by = {r["department"]: r for r in body["rows"]}
    assert set(by) == {"billing", "hr", "stores"}  # traffic without a key is listed too
    assert (by["billing"]["internal_key"], by["billing"]["external_key"]) == (True, True)
    assert (by["hr"]["internal_key"], by["hr"]["external_key"]) == (True, False)
    assert (by["stores"]["internal_key"], by["stores"]["requests_30d"]) == (False, 1)
    assert by["billing"]["requests_30d"] == 2
    last = datetime.fromisoformat(by["billing"]["last_request_at"])
    assert last == NOW - timedelta(minutes=1)
    assert by["hr"]["last_request_at"] is None
    assert body["key_file"] is True
    assert body["claude_enabled"] is True
    assert "sk-" not in response.text


async def test_without_a_key_file_every_department_shows_no_key() -> None:
    body = (await _get("/admin/v1/gateway/keys", _deps([_row(1)]))).json()
    assert body["key_file"] is False
    assert body["rows"] == [
        {
            "department": "billing",
            "internal_key": False,
            "external_key": False,
            "requests_30d": 1,
            "last_request_at": body["rows"][0]["last_request_at"],
        }
    ]
