"""Sign-in routes and the one way a route learns who is calling (Keystone, I-2 and I-3).

Contract: `contracts/openapi/chat.yaml`, tag `auth`, and the `session` and `csrf` schemes.

- `/auth/login`, `/auth/callback`, `/auth/logout`: the BFF side of OIDC authorization code +
  PKCE. The browser holds only an HttpOnly session cookie and a CSRF token; never a token from
  the identity provider (I-3).
- `authenticate(request)`: the verified `Principal`, or the Problem to answer with. Mutating
  requests must echo the CSRF token in `X-CSRF-Token`.

Without Keystone configured, the dev principal (server configuration, `dev_identity`) stands in,
as before. Identity is never read from a body, a query or a client-set header.

Owner: Keystone (Rajesh).
"""

from __future__ import annotations

import html
import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from utinix.api.problems import problem_response
from utinix.keystone import (
    ADMIN_ROLES,
    CONSOLE,
    WORKSPACE,
    Keystone,
    Level,
    Permission,
    Principal,
    SignInError,
    level_from_name,
)
from utinix.vault.ports import AuditEvent

_log = logging.getLogger("utinix.api.auth")

SESSION_COOKIE: Final = "__Host-utinix_session"
CSRF_COOKIE: Final = "__Host-utinix_csrf"
LOGIN_COOKIE: Final = "__Host-utinix_login"
CSRF_HEADER: Final = "X-CSRF-Token"
MUTATING: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
LOGIN_COOKIE_SECONDS: Final = 600

router = APIRouter()


def _keystone(request: Request) -> Keystone | None:
    return getattr(request.app.state, "keystone", None)


def _unauthenticated() -> JSONResponse:
    return problem_response(
        status_code=401,
        title="Sign in first",
        code="unauthenticated",
        detail="This request needs a signed-in session.",
    )


def forbidden(detail: str = "Your roles do not allow this request.") -> JSONResponse:
    return problem_response(status_code=403, title="Not allowed", code="forbidden", detail=detail)


async def authenticate(request: Request) -> Principal | JSONResponse:
    """The verified caller, or the Problem response to return instead."""
    keystone = _keystone(request)
    if keystone is None:
        dev: Principal | None = getattr(request.app.state, "dev_principal", None)
        return dev if dev is not None else _unauthenticated()
    session = await keystone.session(request.cookies.get(SESSION_COOKIE))
    if session is None:
        return _unauthenticated()
    origin = request.headers.get("origin")
    if (
        request.method in MUTATING
        and origin is not None
        and origin.lower() not in keystone.config.allowed_origins
    ):
        # A browser always sends Origin on a cross-origin mutation; one that is not ours is
        # refused even if a CSRF token came with it (threat model O2). No Origin: a non-browser
        # client, still bound by the CSRF token below.
        return problem_response(
            status_code=403,
            title="Request from another site",
            code="origin_not_allowed",
            detail="Changes are accepted only from this site's own pages.",
        )
    if request.method in MUTATING and not session.csrf_ok(request.headers.get(CSRF_HEADER)):
        return problem_response(
            status_code=403,
            title="Missing or wrong CSRF token",
            code="csrf_failed",
            detail=f"Send the {CSRF_COOKIE} cookie's value in the {CSRF_HEADER} header.",
        )
    return session.principal


async def require_permission(request: Request, permission: Permission) -> Principal | JSONResponse:
    """The caller, if their console session's roles allow `permission` (AD-US-17).

    Admin work needs a console session (its 30-minute idle sign-out and second factor), even
    for someone who holds the role; a role withheld for a weak sign-in allows nothing.
    """
    who = await authenticate(request)
    if isinstance(who, JSONResponse):
        return who
    if _keystone(request) is not None and who.app != CONSOLE:
        return problem_response(
            status_code=403,
            title="Sign in to the admin console",
            code="console_sign_in_required",
            detail="Admin work needs a console sign-in: /auth/login?app=console.",
        )
    if permission not in who.permissions:
        return forbidden()
    return who


async def _audit(
    request: Request,
    action: str,
    outcome: Literal["success", "denied"],
    who: Principal | None,
    details: dict[str, str | None],
) -> None:
    """Sign-in, refusal and sign-out to `utinix_audit` (I-11), through the chat services'
    audit repository and keyed user hash. Codes only, never a name or a token (I-1).

    Without a repository (tests, dev identity) there is nothing to write; a failed write is
    logged and the sign-in goes on, as for chat answers (P0 trade-off).
    """
    services = getattr(request.app.state, "chat", None)
    repo = getattr(services, "audit", None)
    keystone = _keystone(request)
    if services is None or repo is None or keystone is None:
        return
    try:
        await repo.record(
            AuditEvent(
                org_id=who.org_id if who else keystone.config.org_id,
                action=action,
                object_type="auth.session",
                outcome=outcome,
                actor_kind="user" if who else "system",
                actor_hmac=services.actor_hmac(who) if who else None,
                details=details,
            )
        )
    except Exception:  # noqa: BLE001 - audit must never block a sign-in (I-11 P0 trade-off)
        _log.exception("auth.audit.failed", extra={"utinix.audit.action": action})


async def _refused(request: Request, keystone: Keystone, code: str) -> None:
    """Log a refused sign-in; audit it only if this browser started one here (#432)."""
    _log.warning("auth.sign_in.refused", extra={"error.type": code})
    if keystone.began_here(request.cookies.get(LOGIN_COOKIE)):
        await _audit(request, "auth.sign_in.refused", "denied", None, {"code": code})


def _not_configured() -> JSONResponse:
    return problem_response(
        status_code=503,
        title="Sign-in is not configured",
        code="sign_in_unavailable",
        detail="This server has no identity provider configured.",
    )


def _origin_host(request: Request) -> str | None:
    """The host the browser used: a dev proxy's X-Forwarded-Host (Vite, Caddy), else Host.

    It only picks among the configured callbacks (`KeystoneConfig.redirect_for`), so a forged
    value can at worst send a sign-in to another of this API's own callback URLs.
    """
    forwarded = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
    return forwarded or request.headers.get("host")


@router.get("/auth/login", operation_id="startSignIn")
async def start_sign_in(
    request: Request,
    return_to: Annotated[str | None, Query(max_length=512)] = None,
    app: Annotated[str, Query(max_length=32)] = WORKSPACE,
    level: Annotated[str | None, Query(max_length=8)] = None,
) -> Response:
    keystone = _keystone(request)
    if keystone is None:
        return _not_configured()
    try:
        wanted: Level | None = level_from_name(level) if level is not None else None
        start = await keystone.begin_sign_in(
            return_to, host=_origin_host(request), app=app, level=wanted
        )
    except ConnectionError:
        # The provider is down or answers nonsense: the contract's 503, not a 500 (#82).
        _log.warning("auth.sign_in.provider_unreachable")
        return problem_response(
            status_code=503,
            title="Sign-in is unavailable",
            code="sign_in_unavailable",
            detail="The identity provider cannot be reached. Try again shortly.",
        )
    except (ValueError, SignInError):
        return problem_response(
            status_code=400,
            title="Unknown sign-in option",
            code="sign_in_option_unknown",
            detail="Use app=workspace or app=console, and level=pwd, mfa or phr.",
        )
    response = RedirectResponse(start.redirect_url, status_code=302)
    # Lax, not Strict: the provider sends the browser back here with a top-level GET, which
    # may be cross-site in production; the cookie must arrive with it.
    response.set_cookie(
        LOGIN_COOKIE,
        start.login_cookie,
        max_age=LOGIN_COOKIE_SECONDS,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


_LANDING = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Signed in</title>
<meta http-equiv="refresh" content="0;url={url}"></head>
<body><p>Signed in. <a href="{url}">Continue</a>.</p></body></html>
"""


@router.get("/auth/callback", operation_id="completeSignIn")
async def complete_sign_in(
    request: Request,
    code: Annotated[str | None, Query(max_length=4096)] = None,
    state: Annotated[str | None, Query(max_length=512)] = None,
    error: Annotated[str | None, Query(max_length=128)] = None,
) -> Response:
    keystone = _keystone(request)
    if keystone is None:
        return _not_configured()
    if error is not None:
        # The provider's own error text is not echoed: it can carry the user's input.
        refusal = keystone.provider_refusal(
            state=state, login_cookie=request.cookies.get(LOGIN_COOKIE)
        )
        await _refused(request, keystone, refusal)
        return problem_response(
            status_code=400,
            title="Sign-in was not completed",
            code="provider_refused",
            detail="The identity provider did not sign you in. Try again.",
        )
    try:
        new = await keystone.complete_sign_in(
            code=code, state=state, login_cookie=request.cookies.get(LOGIN_COOKIE)
        )
        # Signing in again replaces this browser's earlier session instead of leaving it open.
        await keystone.end_session(request.cookies.get(SESSION_COOKIE))
    except SignInError as failure:
        await _refused(request, keystone, failure.code)
        if failure.code == "stronger_sign_in_required":
            return problem_response(
                status_code=401,
                title="A stronger sign-in is needed",
                code=failure.code,
                detail="This app needs a second factor or a security key. Sign in again.",
            )
        inactive = failure.code == "account_inactive"
        return problem_response(
            status_code=403 if inactive else 400,
            title="Sign-in was not completed",
            code=failure.code,
            detail="Your account is not active in Utinix."
            if inactive
            else "The sign-in could not be verified. Start again from the sign-in page.",
        )
    _log.info("auth.sign_in.completed")
    signed_in = await keystone.session(new.session_token)
    if signed_in is not None:
        details: dict[str, str | None] = {
            "app": signed_in.principal.app,
            "level": signed_in.principal.level.acr,
        }
        await _audit(request, "auth.sign_in.completed", "success", signed_in.principal, details)
    # A page, not a 302: the browser then moves to `return_to` as a same-site navigation, so
    # the SameSite=Strict session cookie goes with it.
    url = html.escape(new.return_to, quote=True)
    response = HTMLResponse(_LANDING.format(url=url))
    max_age = max(1, int((new.expires_at - datetime.now(UTC)).total_seconds()))
    response.set_cookie(
        SESSION_COOKIE, new.session_token, max_age=max_age, path="/",
        secure=True, httponly=True, samesite="strict",
    )  # fmt: skip
    response.set_cookie(
        CSRF_COOKIE, new.csrf_token, max_age=max_age, path="/",
        secure=True, httponly=False, samesite="strict",
    )  # fmt: skip
    response.delete_cookie(LOGIN_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/auth/logout", operation_id="signOut")
async def sign_out(request: Request) -> Response:
    keystone = _keystone(request)
    if keystone is None:
        return _not_configured()
    token = request.cookies.get(SESSION_COOKIE)
    who: Principal | None = None  # who signs out; None when the session had already ended
    if await keystone.session(token) is not None:
        # A live session must prove the request is the page's own (CSRF), so another site
        # cannot sign the user out.
        verified = await authenticate(request)
        if isinstance(verified, JSONResponse):
            return verified
        who = verified
    logout_url = await keystone.sign_out(token, host=_origin_host(request))
    if who is None:
        # Expired or unknown: nothing to protect, so just clear the cookies (#82). Nobody
        # signed out, so there is no audit row either (#432).
        _log.info("auth.sign_out.no_session")
    else:
        _log.info("auth.sign_out")
        await _audit(request, "auth.sign_out", "success", who, {"app": who.app})
    response = JSONResponse({"logout_url": logout_url} if logout_url else {})
    for name, httponly in ((SESSION_COOKIE, True), (CSRF_COOKIE, False)):
        response.delete_cookie(name, path="/", secure=True, httponly=httponly, samesite="strict")
    return response


@router.get("/admin/v1/directory", operation_id="getDirectorySettings")
async def get_directory_settings(request: Request) -> Response:
    """The identity provider and sign-in policy this server runs with (AD-US-28), read-only.

    P0 has one organisation and one OIDC provider, set in the server's configuration; changing
    it later goes through a four-eyes ChangeRequest (I-9). No secret is ever returned.
    """
    keystone = _keystone(request)
    if keystone is None:
        return _not_configured()
    who = await require_permission(request, Permission.MANAGE_PLATFORM)
    if isinstance(who, JSONResponse):
        return who
    config = keystone.config
    body: dict[str, object] = {
        "provider": {
            "protocol": "oidc",
            "issuer": config.issuer,
            "client_id": config.client_id,
            "scopes": list(config.scopes),
            "subject_claim": config.subject_claim,
            "groups_claim": config.groups_claim,
            "redirect_uris": [config.redirect_uri, *config.redirect_uris],
        },
        "sign_in": {
            "session_hours": config.session_ttl.total_seconds() / 3600,
            "apps": [
                {
                    "app": app,
                    "idle_minutes": int(policy.idle_timeout.total_seconds() // 60),
                    "min_level": policy.min_level.acr,
                }
                for app, policy in sorted(config.apps.items())
            ],
            "role_levels": {role: level.acr for role, level in sorted(config.role_levels.items())},
        },
        "editable": False,
    }
    _log.info("auth.directory.read")
    return Response(
        json.dumps(body), media_type="application/json", headers={"Cache-Control": "no-store"}
    )


@router.get("/api/v1/me", operation_id="getMe")
async def get_me(request: Request) -> Response:
    who = await authenticate(request)
    if isinstance(who, JSONResponse):
        return who
    user: dict[str, str] = {
        "id": who.user_id,
        "name": who.display_name or who.user_id,
        "role": "org-admin" if who.has_any_role(*ADMIN_ROLES) else "member",
    }
    if who.department:
        user["dept"] = who.department
    body: dict[str, object] = {
        "user": user,
        "workspaces": [],
        "flags": {
            "groups": sorted(who.groups),
            "roles": sorted(who.roles),
            "app": who.app,
            "level": who.level.acr,
            "permissions": sorted(who.permissions),
            "withheld_roles": sorted(who.withheld_roles),
        },
    }
    return Response(
        json.dumps(body), media_type="application/json", headers={"Cache-Control": "no-store"}
    )
