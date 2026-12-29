"""The /admin/v1/gateway read routes: what the admin console shows about the AI gateway (#622).

`contracts/openapi/admin.yaml` is the source of truth. These Pydantic models are hand-written
only because the generator does not exist yet; a contract test asserts they match the YAML.

Everything here is read-only and comes from our own side: Conduit's configuration and the
Cortex catalogue (routes, models, caps, prices), Policy (per-minute limits), Vault's copy of
Conduit's request log (AD-GW-10) and which departments hold a LiteLLM key (never the key
itself). The console never calls the LiteLLM proxy. Identity comes
from the console session only (I-2); the request log is filtered by row-level security in
Vault, so a role that may not read it gets an empty answer, never someone else's rows (I-5).
No route returns text, names or emails: users appear only as a short pseudonym (I-1).

Owner: Conduit (Dasharatha), with Converse admin (Joel) for the screens.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Final, Literal, get_args
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from utinix.api.auth import require_permission
from utinix.api.problems import problem_response
from utinix.conduit.api import read_limits
from utinix.conduit.config import EXTERNAL_ALIASES, GatewayConfig
from utinix.conduit.ports import DepartmentKeys, GatewayOutcome, GatewayPolicyPort, KeyCoverage
from utinix.cortex.catalogue import Catalogue, Price
from utinix.cortex.ports import ChatAlias
from utinix.keystone import Principal
from utinix.keystone.access import Permission
from utinix.vault.ports import (
    Caller,
    GatewayRequestEntry,
    GatewayRequestGroup,
    GatewayRequestGroupBy,
    GatewayRequestQuery,
    GatewayRequestReader,
)

_log = logging.getLogger("utinix.api.gateway_admin")

Provider = Literal["ours", "anthropic"]
Engine = Literal["vllm", "litellm"]
UsageGroup = Literal["department", "alias", "day", "hour"]
_INDIA: Final = ZoneInfo("Asia/Kolkata")  # budgets run by the utility's calendar month

_PURPOSE: Final[Mapping[str, str]] = {
    ChatAlias.REASON.value: "Grounded answers",
    ChatAlias.DRAFT.value: "Letters, tables and files",
    ChatAlias.SWIFT.value: "Sorting and rewriting a question",
    ChatAlias.CLAUDE.value: "Answers when the user picks Claude",
}
# Refused before the model was asked, versus failed after it was asked.
_REFUSED: Final = frozenset(
    {
        "invalid_request",
        "request_too_large",
        "forbidden",
        "policy_unavailable",
        "rate_limited",
        "overloaded",
        "circuit_open",
    }
)
_FAILED: Final = frozenset({"timeout", "unavailable", "bad_output", "error"})
_OUTCOMES: Final = frozenset(get_args(GatewayOutcome))
USER_REF_CHARS: Final = 12  # enough to tell people apart in a table, too short to be the key
MAX_PAGE: Final = 200
MAX_WINDOW_HOURS: Final = 24 * 31
_MILLION: Final = 1_000_000


@dataclass(frozen=True, slots=True)
class ProxyPin:
    """The LiteLLM proxy's pinned settings (#620), as the server generated them."""

    timeout_s: int
    retries: int
    cooldowns: bool
    background_health_checks: bool


@dataclass(frozen=True, slots=True)
class GatewayAdmin:
    """What the gateway admin routes read, built once at start-up by `utinix_server.main`."""

    config: GatewayConfig
    catalogue: Catalogue
    policy: GatewayPolicyPort
    engine: Engine
    proxy: ProxyPin | None
    requests: GatewayRequestReader | None
    keys: DepartmentKeys | None = None  # None: no key file, every call uses the default key


# ---- response models (admin.yaml components) ------------------------------------------------


class GatewayProxy(BaseModel):
    timeout_s: int
    retries: int
    cooldowns: bool
    background_health_checks: bool


class GatewayAlias(BaseModel):
    alias: str
    purpose: str
    server: str
    provider: Provider
    model: str
    outside: bool
    thinking: bool
    max_output_tokens: int
    first_token_timeout_s: float
    total_timeout_s: float
    max_concurrent: int | None
    counted_as_question: bool
    price_input_per_mtok: float | None
    price_output_per_mtok: float | None


class GatewayRouting(BaseModel):
    route: str
    engine: Engine
    max_concurrent: int
    claude_enabled: bool
    proxy: GatewayProxy | None
    aliases: list[GatewayAlias]


class GatewayLimitValues(BaseModel):
    user_questions_per_minute: int
    user_tokens_per_minute: int
    user_burst_tokens: int
    department_tokens_per_minute: int
    department_burst_tokens: int


class LockedPolicy(BaseModel):
    key: str
    label: str
    value: str


class GatewayPolicies(BaseModel):
    limits: GatewayLimitValues
    max_context_tokens: int
    max_input_chars: int
    max_messages: int
    request_log_retention_days: int
    stores_prompt_text: bool
    outside_models: list[str]
    monthly_budgets_enabled: bool
    locked: list[LockedPolicy]


class GatewayRequestItem(BaseModel):
    request_id: uuid.UUID
    started_at: datetime
    alias: str
    model: str | None
    provider: Provider
    outside: bool
    department: str | None
    user_ref: str
    reserved_tokens: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    first_token_ms: int | None
    outcome: str
    cost_inr: float | None


class GatewayRequestPage(BaseModel):
    items: list[GatewayRequestItem]
    next_cursor: str | None


class OutcomeCount(BaseModel):
    outcome: str
    requests: int


class AliasStats(BaseModel):
    alias: str
    requests: int
    prompt_tokens: int
    completion_tokens: int
    p50_latency_ms: int | None
    p95_latency_ms: int | None
    p95_first_token_ms: int | None
    cost_inr: float | None


class GatewayOverview(BaseModel):
    since: datetime
    until: datetime
    requests: int
    refused: int
    failed: int
    outside_requests: int
    cost_inr: float | None
    by_outcome: list[OutcomeCount]
    by_alias: list[AliasStats]


class UsageRow(BaseModel):
    key: str | None
    requests: int
    prompt_tokens: int
    completion_tokens: int
    cost_inr: float | None


class GatewayUsage(BaseModel):
    since: datetime
    until: datetime
    group_by: UsageGroup
    priced: bool
    rows: list[UsageRow]
    total: UsageRow


class GatewayBudgetRow(BaseModel):
    department: str | None
    requests: int
    prompt_tokens: int
    completion_tokens: int
    cost_inr: float | None
    limit_inr: float | None
    used_pct: float | None


class GatewayBudgets(BaseModel):
    since: datetime
    until: datetime
    enabled: bool
    priced: bool
    rows: list[GatewayBudgetRow]
    total: UsageRow


class GatewayKeyRow(BaseModel):
    department: str
    internal_key: bool
    external_key: bool
    requests_30d: int
    last_request_at: datetime | None


class GatewayKeys(BaseModel):
    key_file: bool
    claude_enabled: bool
    rows: list[GatewayKeyRow]


# ---- helpers --------------------------------------------------------------------------------


def _unavailable(what: str) -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="Gateway data unavailable",
        code="gateway_data_unavailable",
        detail=f"The {what} cannot be read now. Try again later.",
    )


def _bad_request(code: str, detail: str) -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_400_BAD_REQUEST, title="Bad request", code=code, detail=detail
    )


def _caller(who: Principal) -> Caller:
    """The verified caller as Vault takes it (I-2); the dev principal's string id becomes a
    UUID derived from its organisation, as in `ingestion.caller_of`."""
    try:
        user = uuid.UUID(who.user_id)
    except ValueError:
        user = uuid.uuid5(who.org_id, who.user_id)
    return Caller(org_id=who.org_id, user_id=user, roles=who.roles)


def _aware(moment: datetime | None, default: datetime) -> datetime:
    if moment is None:
        return default
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _window(
    since: datetime | None, until: datetime | None, default: timedelta
) -> tuple[datetime, datetime] | JSONResponse:
    end = _aware(until, datetime.now(UTC))
    start = _aware(since, end - default)
    if start >= end:
        return _bad_request("invalid_window", "since must be before until.")
    if end - start > timedelta(hours=MAX_WINDOW_HOURS):
        return _bad_request("invalid_window", "The window is at most 31 days.")
    return start, end


def _server(catalogue: Catalogue, alias: str) -> str | None:
    spec = catalogue.aliases.get(alias)
    return None if spec is None else spec.server


def _price(catalogue: Catalogue, alias: str) -> Price | None:
    server = _server(catalogue, alias)
    if server is None:
        return None
    if server in catalogue.external:
        return catalogue.external[server].price
    found = catalogue.servers.get(server)
    return None if found is None else found.price


def _cost(catalogue: Catalogue, alias: str, prompt: int, completion: int) -> float | None:
    """Rupees for these tokens at the catalogue's price, or `None` when it has no price."""
    price = _price(catalogue, alias)
    if price is None:
        return None
    rupees = (prompt * price.input_per_mtok + completion * price.output_per_mtok) / _MILLION
    return round(rupees, 2)


def _sum_costs(costs: Iterable[float | None]) -> float | None:
    """A total is known only when every part of it is."""
    parts = list(costs)
    if any(c is None for c in parts):
        return None
    return round(sum(c for c in parts if c is not None), 2)


def _provider(catalogue: Catalogue, alias: str) -> Provider:
    server = _server(catalogue, alias)
    return "anthropic" if server is not None and server in catalogue.external else "ours"


def _encode_cursor(entry: GatewayRequestEntry) -> str:
    raw = f"{entry.started_at.isoformat()}|{entry.request_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID] | None:
    try:
        moment, request_id = base64.urlsafe_b64decode(cursor.encode("ascii")).decode().split("|")
        started = datetime.fromisoformat(moment)
        if started.tzinfo is None:
            return None
        return started, uuid.UUID(request_id)
    except (ValueError, UnicodeError, binascii.Error):
        return None


# ---- builders (pure; the routes below only add I/O) ------------------------------------------


def routing_view(deps: GatewayAdmin) -> GatewayRouting:
    cfg, cat = deps.config, deps.catalogue
    aliases: list[GatewayAlias] = []
    for alias in sorted(cfg.route.aliases, key=lambda a: a.value):
        spec = cat.aliases[alias.value]
        outside = spec.server in cat.external
        model = cat.external[spec.server].model if outside else cat.servers[spec.server].model
        price = _price(cat, alias.value)
        aliases.append(
            GatewayAlias(
                alias=alias.value,
                purpose=_PURPOSE.get(alias.value, ""),
                server=spec.server,
                provider=_provider(cat, alias.value),
                model=model,
                outside=outside,
                thinking=spec.thinking,
                max_output_tokens=cfg.max_output_tokens[alias],
                first_token_timeout_s=spec.first_token_timeout_s,
                total_timeout_s=spec.total_timeout_s,
                max_concurrent=cfg.alias_max_concurrent.get(alias),
                counted_as_question=alias in cfg.request_counted_aliases,
                price_input_per_mtok=None if price is None else price.input_per_mtok,
                price_output_per_mtok=None if price is None else price.output_per_mtok,
            )
        )
    proxy = deps.proxy
    return GatewayRouting(
        route=cfg.route.name,
        engine=deps.engine,
        max_concurrent=cfg.max_concurrent_generations,
        claude_enabled=bool(cfg.route.aliases & EXTERNAL_ALIASES),
        proxy=None
        if proxy is None
        else GatewayProxy(
            timeout_s=proxy.timeout_s,
            retries=proxy.retries,
            cooldowns=proxy.cooldowns,
            background_health_checks=proxy.background_health_checks,
        ),
        aliases=aliases,
    )


def _locked(deps: GatewayAdmin, outside: list[str]) -> list[LockedPolicy]:
    cfg = deps.config
    cap = cfg.alias_max_concurrent.get(ChatAlias.CLAUDE)
    rows = [
        LockedPolicy(
            key="outside_models",
            label="Outside models",
            value=(
                f"On: {', '.join(outside)} only, when a user picks it (ADR 0030)"
                if outside
                else "Off"
            ),
        ),
        LockedPolicy(key="request_log_retention", label="Request log kept", value="180 days"),
        LockedPolicy(key="prompt_text", label="Question text in the request log", value="None"),
        LockedPolicy(
            key="concurrency",
            label="Answers at once",
            value=f"{cfg.max_concurrent_generations} in total"
            + (f", {cap} for Claude" if cap is not None else ""),
        ),
    ]
    if deps.proxy is not None:
        rows.append(
            LockedPolicy(
                key="proxy",
                label="LiteLLM proxy",
                value=(
                    "No retries, no cooldown, no background prompt; "
                    f"gives up after {deps.proxy.timeout_s} s, after Conduit"
                ),
            )
        )
    return rows


async def policies_view(deps: GatewayAdmin) -> GatewayPolicies:
    """Raises `ValueError` on a broken policy value and the store's error on an outage."""
    limits = await read_limits(deps.policy)
    cfg, cat = deps.config, deps.catalogue
    outside = sorted(
        cat.external[cat.aliases[a.value].server].model
        for a in cfg.route.aliases & EXTERNAL_ALIASES
    )
    return GatewayPolicies(
        limits=GatewayLimitValues(
            user_questions_per_minute=limits.user_questions_per_minute,
            user_tokens_per_minute=limits.user_tokens_per_minute,
            user_burst_tokens=limits.user_burst_tokens,
            department_tokens_per_minute=limits.department_tokens_per_minute,
            department_burst_tokens=limits.department_burst_tokens,
        ),
        max_context_tokens=cfg.max_context_tokens,
        max_input_chars=cfg.max_input_chars,
        max_messages=cfg.max_messages,
        request_log_retention_days=cfg.retention_days,
        stores_prompt_text=False,
        outside_models=outside,
        monthly_budgets_enabled=False,  # LiteLLM's budgets are not wired to Conduit yet (#586)
        locked=_locked(deps, outside),
    )


def request_item(cat: Catalogue, entry: GatewayRequestEntry) -> GatewayRequestItem:
    provider = _provider(cat, entry.alias)
    return GatewayRequestItem(
        request_id=entry.request_id,
        started_at=entry.started_at,
        alias=entry.alias,
        model=entry.model,
        provider=provider,
        outside=provider != "ours",
        department=entry.department,
        user_ref=entry.user_hmac[:USER_REF_CHARS],
        reserved_tokens=entry.reserved_tokens,
        prompt_tokens=entry.prompt_tokens,
        completion_tokens=entry.completion_tokens,
        latency_ms=entry.latency_ms,
        first_token_ms=entry.first_token_ms,
        outcome=entry.outcome,
        cost_inr=_cost(cat, entry.alias, entry.prompt_tokens, entry.completion_tokens),
    )


def overview_view(
    cat: Catalogue,
    since: datetime,
    until: datetime,
    by_alias: list[GatewayRequestGroup],
    by_outcome: list[GatewayRequestGroup],
) -> GatewayOverview:
    outcomes: dict[str, int] = {}
    for group in by_outcome:
        key = group.key or "error"
        outcomes[key] = outcomes.get(key, 0) + group.requests
    stats = [
        AliasStats(
            alias=g.alias,
            requests=g.requests,
            prompt_tokens=g.prompt_tokens,
            completion_tokens=g.completion_tokens,
            p50_latency_ms=g.p50_latency_ms,
            p95_latency_ms=g.p95_latency_ms,
            p95_first_token_ms=g.p95_first_token_ms,
            cost_inr=_cost(cat, g.alias, g.prompt_tokens, g.completion_tokens),
        )
        for g in by_alias
    ]
    return GatewayOverview(
        since=since,
        until=until,
        requests=sum(outcomes.values()),
        refused=sum(n for o, n in outcomes.items() if o in _REFUSED),
        failed=sum(n for o, n in outcomes.items() if o in _FAILED),
        outside_requests=sum(s.requests for s in stats if _provider(cat, s.alias) != "ours"),
        cost_inr=_sum_costs(s.cost_inr for s in stats) if stats else 0.0,
        by_outcome=[OutcomeCount(outcome=o, requests=n) for o, n in sorted(outcomes.items())],
        by_alias=stats,
    )


def usage_view(
    cat: Catalogue,
    since: datetime,
    until: datetime,
    group_by: UsageGroup,
    groups: list[GatewayRequestGroup],
) -> GatewayUsage:
    merged: dict[str | None, list[GatewayRequestGroup]] = {}
    for group in groups:
        merged.setdefault(group.key, []).append(group)

    def row(key: str | None, parts: list[GatewayRequestGroup]) -> UsageRow:
        return UsageRow(
            key=key,
            requests=sum(p.requests for p in parts),
            prompt_tokens=sum(p.prompt_tokens for p in parts),
            completion_tokens=sum(p.completion_tokens for p in parts),
            cost_inr=_sum_costs(
                _cost(cat, p.alias, p.prompt_tokens, p.completion_tokens) for p in parts
            ),
        )

    rows = [row(key, parts) for key, parts in merged.items()]
    total = row(None, groups)
    return GatewayUsage(
        since=since,
        until=until,
        group_by=group_by,
        priced=all(_price(cat, g.alias) is not None for g in groups),
        rows=rows,
        total=total
        if groups
        else UsageRow(key=None, requests=0, prompt_tokens=0, completion_tokens=0, cost_inr=0.0),
    )


def month_start(now: datetime) -> datetime:
    """00:00 on the 1st of `now`'s month, India time: the period a monthly budget covers."""
    return now.astimezone(_INDIA).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def budgets_view(
    cat: Catalogue, since: datetime, until: datetime, groups: list[GatewayRequestGroup]
) -> GatewayBudgets:
    """Each department's spend this month. No monthly limit is set yet (#586): `limit_inr` and
    `used_pct` stay `None` until Policy holds one, so the console never shows an invented cap."""
    usage = usage_view(cat, since, until, "department", groups)
    rows = [
        GatewayBudgetRow(
            department=r.key,
            requests=r.requests,
            prompt_tokens=r.prompt_tokens,
            completion_tokens=r.completion_tokens,
            cost_inr=r.cost_inr,
            limit_inr=None,
            used_pct=None,
        )
        for r in usage.rows
    ]
    return GatewayBudgets(
        since=since, until=until, enabled=False, priced=usage.priced, rows=rows, total=usage.total
    )


def keys_view(deps: GatewayAdmin, groups: list[GatewayRequestGroup]) -> GatewayKeys:
    """Which departments hold a key, and when each last called the gateway. Departments come
    from the key file and from the request log, so one with traffic but no key shows too."""
    coverage: Mapping[str, KeyCoverage] = deps.keys.coverage() if deps.keys is not None else {}
    seen: dict[str, tuple[int, datetime | None]] = {}
    for g in groups:
        if g.key is None:
            continue
        name = g.key.casefold()
        count, last = seen.get(name, (0, None))
        newest = g.last_started_at if last is None or (g.last_started_at or last) > last else last
        seen[name] = (count + g.requests, newest)
    rows = [
        GatewayKeyRow(
            department=name,
            internal_key=name in coverage and coverage[name].internal,
            external_key=name in coverage and coverage[name].external,
            requests_30d=seen.get(name, (0, None))[0],
            last_request_at=seen.get(name, (0, None))[1],
        )
        for name in sorted(set(coverage) | set(seen))
    ]
    return GatewayKeys(
        key_file=deps.keys is not None, claude_enabled=deps.config.external_models, rows=rows
    )


def _request_query(  # noqa: PLR0913, PLR0917 - the request-log filters, checked in one place
    since: datetime | None,
    until: datetime | None,
    alias: str | None,
    outcome: str | None,
    department: str | None,
    cursor: str | None,
    limit: int,
) -> GatewayRequestQuery | JSONResponse:
    window = _window(since, until, timedelta(hours=24))
    if isinstance(window, JSONResponse):
        return window
    if outcome is not None and outcome not in _OUTCOMES:
        return _bad_request("invalid_outcome", "outcome is not a request-log outcome.")
    after = None
    if cursor is not None:
        after = _decode_cursor(cursor)
        if after is None:
            return _bad_request("invalid_cursor", "cursor is not one this API returned.")
    return GatewayRequestQuery(
        since=window[0],
        until=window[1],
        alias=alias,
        outcome=outcome,
        department=department,
        after=after,
        limit=limit,
    )


# ---- routes ---------------------------------------------------------------------------------


def build_router(deps: GatewayAdmin | None) -> APIRouter:
    router = APIRouter()

    async def _who(request: Request) -> Principal | JSONResponse:
        return await require_permission(request, Permission.VIEW_DASHBOARDS)

    @router.get(
        "/admin/v1/gateway/routing",
        operation_id="getGatewayRouting",
        response_model=GatewayRouting,
    )
    async def get_routing(request: Request) -> GatewayRouting | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None:
            return _unavailable("gateway configuration")
        return routing_view(deps)

    @router.get(
        "/admin/v1/gateway/policies",
        operation_id="getGatewayPolicies",
        response_model=GatewayPolicies,
    )
    async def get_policies(request: Request) -> GatewayPolicies | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None:
            return _unavailable("gateway configuration")
        try:
            async with asyncio.timeout(deps.config.policy_timeout_s):  # as admission waits
                return await policies_view(deps)
        except (LookupError, ValueError, ConnectionError, TimeoutError) as error:
            _log.warning(
                "api.gateway_admin.policy_unavailable", extra={"error.type": type(error).__name__}
            )
            return _unavailable("gateway policy")

    @router.get(
        "/admin/v1/gateway/requests",
        operation_id="listGatewayRequests",
        response_model=GatewayRequestPage,
    )
    async def list_requests(  # noqa: PLR0913 - one argument per filter in the contract
        request: Request,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        alias: Annotated[str | None, Query(max_length=64)] = None,
        outcome: Annotated[str | None, Query(max_length=64)] = None,
        department: Annotated[str | None, Query(max_length=120)] = None,
        cursor: Annotated[str | None, Query(max_length=200)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    ) -> GatewayRequestPage | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None or deps.requests is None:
            return _unavailable("request log")
        query = _request_query(since, until, alias, outcome, department, cursor, limit)
        if isinstance(query, JSONResponse):
            return query
        try:
            entries = await deps.requests.page(_caller(who), query)
        except ConnectionError:
            _log.warning("api.gateway_admin.request_log_unavailable")
            return _unavailable("request log")
        return GatewayRequestPage(
            items=[request_item(deps.catalogue, e) for e in entries],
            next_cursor=_encode_cursor(entries[-1]) if len(entries) == query.limit else None,
        )

    @router.get(
        "/admin/v1/gateway/overview",
        operation_id="getGatewayOverview",
        response_model=GatewayOverview,
    )
    async def get_overview(
        request: Request,
        hours: Annotated[int, Query(ge=1, le=MAX_WINDOW_HOURS)] = 24,
    ) -> GatewayOverview | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None or deps.requests is None:
            return _unavailable("request log")
        until = datetime.now(UTC)
        since = until - timedelta(hours=hours)
        caller = _caller(who)
        try:
            by_alias = await deps.requests.totals(caller, since, until, "alias")
            by_outcome = await deps.requests.totals(caller, since, until, "outcome")
        except ConnectionError:
            _log.warning("api.gateway_admin.request_log_unavailable")
            return _unavailable("request log")
        return overview_view(deps.catalogue, since, until, by_alias, by_outcome)

    @router.get(
        "/admin/v1/gateway/usage",
        operation_id="getGatewayUsage",
        response_model=GatewayUsage,
    )
    async def get_usage(
        request: Request,
        since: datetime | None = None,
        until: datetime | None = None,
        group_by: UsageGroup = "department",
    ) -> GatewayUsage | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None or deps.requests is None:
            return _unavailable("request log")
        window = _window(since, until, timedelta(days=30))
        if isinstance(window, JSONResponse):
            return window
        by: GatewayRequestGroupBy = group_by
        try:
            groups = await deps.requests.totals(_caller(who), window[0], window[1], by)
        except ConnectionError:
            _log.warning("api.gateway_admin.request_log_unavailable")
            return _unavailable("request log")
        return usage_view(deps.catalogue, window[0], window[1], group_by, groups)

    _request_detail_route(router, deps)
    _spend_routes(router, deps)
    return router


def _request_detail_route(router: APIRouter, deps: GatewayAdmin | None) -> None:
    """One row of the request log, for the console's request panel."""

    async def _who(request: Request) -> Principal | JSONResponse:
        return await require_permission(request, Permission.VIEW_DASHBOARDS)

    @router.get(
        "/admin/v1/gateway/requests/{request_id}",
        operation_id="getGatewayRequest",
        response_model=GatewayRequestItem,
    )
    async def get_request(
        request: Request, request_id: uuid.UUID
    ) -> GatewayRequestItem | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None or deps.requests is None:
            return _unavailable("request log")
        try:
            entry = await deps.requests.one(_caller(who), request_id)
        except ConnectionError:
            _log.warning("api.gateway_admin.request_log_unavailable")
            return _unavailable("request log")
        if entry is None:  # none, or row-level security hides it: the same answer (I-5)
            return problem_response(
                status_code=status.HTTP_404_NOT_FOUND,
                title="Not found",
                code="request_not_found",
                detail="No such request in the log you may see.",
            )
        return request_item(deps.catalogue, entry)


def _spend_routes(router: APIRouter, deps: GatewayAdmin | None) -> None:
    """Budgets and keys: what each department spends this month and which keys it holds."""

    async def _who(request: Request) -> Principal | JSONResponse:
        return await require_permission(request, Permission.VIEW_DASHBOARDS)

    @router.get(
        "/admin/v1/gateway/budgets",
        operation_id="getGatewayBudgets",
        response_model=GatewayBudgets,
    )
    async def get_budgets(request: Request) -> GatewayBudgets | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None or deps.requests is None:
            return _unavailable("request log")
        until = datetime.now(UTC)
        since = month_start(until)
        try:
            groups = await deps.requests.totals(_caller(who), since, until, "department")
        except ConnectionError:
            _log.warning("api.gateway_admin.request_log_unavailable")
            return _unavailable("request log")
        return budgets_view(deps.catalogue, since, until, groups)

    @router.get(
        "/admin/v1/gateway/keys",
        operation_id="getGatewayKeys",
        response_model=GatewayKeys,
    )
    async def get_keys(request: Request) -> GatewayKeys | JSONResponse:
        who = await _who(request)
        if isinstance(who, JSONResponse):
            return who
        if deps is None or deps.requests is None:
            return _unavailable("request log")
        until = datetime.now(UTC)
        try:
            groups = await deps.requests.totals(
                _caller(who), until - timedelta(days=30), until, "department"
            )
        except ConnectionError:
            _log.warning("api.gateway_admin.request_log_unavailable")
            return _unavailable("request log")
        return keys_view(deps, groups)
