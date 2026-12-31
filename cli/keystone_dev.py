"""Dev-only Keycloak for Keystone on the Spark: one realm, test users per group, CLI sign-in.

    cli/utinix keystone up       start the LAN proxy and utinix-keycloak; set up the realm
    cli/utinix keystone down     stop and remove the container (the realm is rebuilt by `up`)
    cli/utinix keystone status   is it up; the test users and their groups
    cli/utinix keystone login U  sign in as test user U through the real login page; show /me

The realm `utinix` has the organisation's directory groups (read from the dev database), a
confidential client `utinix-api` that must use PKCE S256, and an `employee_id` attribute that
Keystone uses as the subject, so a sign-in finds the synthetic staff record and its roles.

Test users are synthetic staff. Passwords are random, kept in ~/.local/state/utinix-dev
(mode 600), never printed: the CLI signs in with them by filling the login form, as a
browser would.

Keycloak listens on 127.0.0.1:18080 but tells browsers its LAN address (`lan_proxy`, HTTPS), so
the login page works from any machine on the office LAN. The API reaches it on that address too
and trusts the proxy's local CA (SSL_CERT_FILE); its token calls stay on the Spark.
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import lan_proxy  # same folder
from dev_chat import ORG_ID, RUNTIME, db_url, secret  # same folder
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import text

CONTAINER = "utinix-keycloak"
IMAGE = "quay.io/keycloak/keycloak:26.8.2"
THEMES = Path(__file__).resolve().parent.parent / "deploy" / "keystone" / "themes"
# The container mounts this copy, not the checkout: `up` from another checkout or worktree finds
# the same container, and a deleted worktree cannot take the sign-in pages with it.
THEME_COPY = RUNTIME / "keycloak-theme"
KC_PORT = 18080
KC_URL = f"http://127.0.0.1:{KC_PORT}"
REALM = "utinix"
ISSUER = f"{lan_proxy.KEYCLOAK_URL}/realms/{REALM}"  # what browsers and tokens see
LOCAL_DISCOVERY = f"{KC_URL}/realms/{REALM}/.well-known/openid-configuration"
CLIENT_ID = "utinix-api"
API_URL = "http://127.0.0.1:8000"
REDIRECT_URI = f"{API_URL}/auth/callback"
# A web developer's own Vite dev server (chat :5173, admin :5174) proxying /api and /auth to
# the Spark's API: sign-in comes back to their localhost, where Secure cookies are allowed.
LOCAL_DEV_CALLBACKS = tuple(
    f"http://{host}:{port}/auth/callback"
    for host in ("localhost", "127.0.0.1")
    for port in (5173, 5174)
)
REDIRECT_URIS = (REDIRECT_URI, *lan_proxy.CALLBACKS, *LOCAL_DEV_CALLBACKS)  # first: the default
SESSION_COOKIE = "__Host-utinix_session"
CSRF_COOKIE = "__Host-utinix_csrf"
LOGIN_COOKIE = "__Host-utinix_login"
ADMIN_PASSWORD = "keycloak-admin-password"  # noqa: S105 - the name of a runtime file
CLIENT_SECRET = "keycloak-client-secret"  # noqa: S105 - the name of a runtime file


@dataclass(frozen=True)
class TestUser:
    username: str
    employee_id: str
    groups: tuple[str, ...]


# Directory groups each test user is in. hr-commercial is in both; groups the database does not
# know map to nothing on sign-in.
USERS = (
    TestUser("hr-staff", "KP00047", ("all-staff", "hr")),
    TestUser("commercial-staff", "KP00014", ("all-staff", "commercial")),
    TestUser("hr-commercial", "KP00052", ("all-staff", "hr", "commercial")),
    TestUser("platform-admin", "KP00114", ("all-staff", "it")),
    TestUser("knowledge-owner", "KP00109", ("all-staff", "field-staff", "safety")),
)


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)  # noqa: S603, S607 - fixed argv


def password(user: str) -> str:
    return secret(f"keycloak-{user}-password")


def _wait_ready(seconds: int = 120) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            ready = httpx.get(f"{KC_URL}/realms/master", timeout=3).status_code == 200
        except httpx.HTTPError:
            ready = False  # not listening yet: Keycloak is still starting
        if ready:
            return
        time.sleep(2)
    sys.exit(
        f"Keycloak did not answer on {KC_URL} within {seconds} s; see `docker logs {CONTAINER}`"
    )


def _refresh_theme() -> None:
    """Copy this checkout's theme into `THEME_COPY`, in place.

    The folder itself is never replaced, so a running container's mount sees the new files, and
    `start-dev` does not cache themes: a theme change needs no new container."""
    THEME_COPY.mkdir(parents=True, exist_ok=True)
    for child in THEME_COPY.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    shutil.copytree(THEMES / "utinix", THEME_COPY, dirs_exist_ok=True)


def _start_container() -> None:
    public = lan_proxy.KEYCLOAK_URL
    _refresh_theme()
    theme = str(THEME_COPY)
    found = _docker(
        "inspect", "-f",
        '{{.State.Running}}|{{index .Config.Labels "utinix.hostname"}}'
        '|{{index .Config.Labels "utinix.theme"}}',
        CONTAINER, check=False,
    )  # fmt: skip
    running, _, made_for = found.stdout.strip().partition("|")
    if found.returncode == 0 and made_for != f"{public}|{theme}":
        # Made for another address, or without the theme copy: the realm is rebuilt anyway.
        _docker("rm", "-f", CONTAINER)
    elif found.returncode == 0:
        if running != "true":
            _docker("start", CONTAINER)
        return
    _docker(
        "run", "-d", "--name", CONTAINER, "-p", f"127.0.0.1:{KC_PORT}:8080",
        "--label", f"utinix.hostname={public}",
        "--label", f"utinix.theme={theme}",
        "-v", f"{theme}:/opt/keycloak/themes/utinix:ro",
        "-e", "KC_BOOTSTRAP_ADMIN_USERNAME=admin",
        "-e", f"KC_BOOTSTRAP_ADMIN_PASSWORD={secret(ADMIN_PASSWORD)}",
        IMAGE, "start-dev", f"--hostname={public}", "--hostname-backchannel-dynamic=true",
        "--proxy-headers=xforwarded",
    )  # fmt: skip


class Admin:
    """Keycloak's admin REST API, as the bootstrap admin."""

    def __init__(self) -> None:
        token = httpx.post(
            f"{KC_URL}/realms/master/protocol/openid-connect/token",
            data={"grant_type": "password", "client_id": "admin-cli", "username": "admin",
                  "password": secret(ADMIN_PASSWORD)},
            timeout=10,
        )  # fmt: skip
        token.raise_for_status()
        self.http = httpx.Client(
            base_url=f"{KC_URL}/admin/realms",
            headers={"Authorization": f"Bearer {token.json()['access_token']}"},
            timeout=20,
        )

    def ensure(self, path: str, body: dict[str, object], find: str | None = None) -> str | None:
        """Create at `path`; on conflict update the existing one found by `find` (a GET path)."""
        created = self.http.post(path, json=body)
        if created.status_code == 409 and find is not None:
            [existing] = self.http.get(find).json()
            self.http.put(f"{path}/{existing['id']}", json=body).raise_for_status()
            return str(existing["id"])
        created.raise_for_status()
        location = created.headers.get("location", "")
        return location.rsplit("/", 1)[-1] or None


def _directory_groups() -> list[str]:
    engine = create_sync_engine(db_url("postgres", secret("db-admin-password")))
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT name FROM identity.user_group WHERE org_id = :o AND source = 'idp' "
                    "ORDER BY name"
                ),
                {"o": ORG_ID},
            )
            return [str(r[0]) for r in rows]
    finally:
        engine.dispose()


def _staff_names(employee_ids: list[str]) -> dict[str, str]:
    engine = create_sync_engine(db_url("postgres", secret("db-admin-password")))
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT idp_subject, display_name FROM identity.app_user "
                    "WHERE org_id = :o AND idp_subject = ANY(:s)"
                ),
                {"o": ORG_ID, "s": employee_ids},
            )
            return {str(r[0]): str(r[1]) for r in rows}
    finally:
        engine.dispose()


def _realm(admin: Admin) -> None:
    realm: dict[str, object] = {
        "realm": REALM,
        "enabled": True,
        "displayName": "Utinix (dev)",
        "loginTheme": "utinix",  # deploy/keystone/themes, copied and mounted by _start_container
        "loginWithEmailAllowed": False,
        "registrationAllowed": False,
        "resetPasswordAllowed": False,
        "bruteForceProtected": True,
        "ssoSessionIdleTimeout": 1800,
        "ssoSessionMaxLifespan": 28800,
        "accessTokenLifespan": 300,
    }
    created = admin.http.post("", json=realm)
    if created.status_code == 409:
        admin.http.put(f"/{REALM}", json=realm).raise_for_status()
    else:
        created.raise_for_status()

    # employee_id: set by admins only, never by the user; Keystone's subject.
    profile = admin.http.get(f"/{REALM}/users/profile").json()
    attributes = [a for a in profile["attributes"] if a["name"] != "employee_id"]
    attributes.append(
        {
            "name": "employee_id",
            "displayName": "Employee ID",
            "permissions": {"view": ["admin"], "edit": ["admin"]},
            "validations": {"length": {"min": 1, "max": 64}},
        }
    )
    profile["attributes"] = attributes
    admin.http.put(f"/{REALM}/users/profile", json=profile).raise_for_status()


def _origins_root() -> set[str]:
    """The root of each origin a callback is on: where sign-out may return to."""
    return {f"{u.scheme}://{u.netloc}/" for u in map(urlparse, REDIRECT_URIS)}


def _client(admin: Admin) -> None:
    mappers = [
        {
            "name": "groups",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-group-membership-mapper",
            "config": {"claim.name": "groups", "full.path": "false", "id.token.claim": "true",
                       "access.token.claim": "false", "userinfo.token.claim": "true"},
        },
        {
            "name": "employee_id",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-usermodel-attribute-mapper",
            "config": {"user.attribute": "employee_id", "claim.name": "employee_id",
                       "jsonType.label": "String", "id.token.claim": "true",
                       "access.token.claim": "false", "userinfo.token.claim": "true"},
        },
    ]  # fmt: skip
    client: dict[str, object] = {
        "clientId": CLIENT_ID,
        "name": "Utinix API (BFF)",
        "protocol": "openid-connect",
        "publicClient": False,
        "secret": secret(CLIENT_SECRET),
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "redirectUris": list(REDIRECT_URIS),
        "webOrigins": [],
        "attributes": {
            "pkce.code.challenge.method": "S256",
            "post.logout.redirect.uris": "+",  # the same list as redirectUris
            # Keystone asks for these names (acr_values) and reads them back from `acr`.
            "acr.loa.map": '{"pwd":"1","mfa":"2","phr":"3"}',
        },
        "protocolMappers": mappers,
    }

    # Keystone's sign-out sends the browser back to the root of the origin it used (#82).
    attributes: dict[str, str] = client["attributes"]  # pyright: ignore[reportAssignmentType] - the literal above
    attributes["post.logout.redirect.uris"] = "##".join(sorted(_origins_root()))
    found = admin.http.get(f"/{REALM}/clients", params={"clientId": CLIENT_ID}).json()
    if found:
        client_id = found[0]["id"]
        admin.http.put(f"/{REALM}/clients/{client_id}", json=client).raise_for_status()
        existing = {m["name"]: m["id"] for m in found[0].get("protocolMappers", [])}
        for mapper in mappers:
            if mapper["name"] in existing:
                admin.http.put(
                    f"/{REALM}/clients/{client_id}/protocol-mappers/models/"
                    f"{existing[mapper['name']]}",
                    json={**mapper, "id": existing[mapper["name"]]},
                ).raise_for_status()
            else:
                admin.http.post(
                    f"/{REALM}/clients/{client_id}/protocol-mappers/models", json=mapper
                ).raise_for_status()
    else:
        admin.http.post(f"/{REALM}/clients", json=client).raise_for_status()


BROWSER_FLOW = "utinix browser"
# Sign-in levels (AD-SH-01, ADR 0011 decision 10): each level adds a step to the ones below it.
# Level 3 asks for the security key at every sign-in (max age 0).
LEVELS = (
    (1, "auth-username-password-form", "36000"),
    (2, "auth-otp-form", "36000"),
    (3, "webauthn-authenticator", "0"),
)


def _levels_flow(admin: Admin) -> None:
    """A browser flow that signs in at the level the client asks for (Keycloak step-up)."""
    base = f"/{REALM}/authentication"
    admin.http.put(f"/{REALM}", json={"browserFlow": "browser"}).raise_for_status()
    for flow in admin.http.get(f"{base}/flows").json():
        if flow["alias"] == BROWSER_FLOW:  # rebuild: the steps always match this file
            admin.http.delete(f"{base}/flows/{flow['id']}").raise_for_status()
    admin.http.post(
        f"{base}/flows",
        json={"alias": BROWSER_FLOW, "providerId": "basic-flow", "topLevel": True,
              "builtIn": False, "description": "Cookie, else sign in at the level asked for"},
    ).raise_for_status()  # fmt: skip

    def add(parent: str, provider: str | None = None, subflow: str | None = None) -> None:
        if subflow is None:
            body: dict[str, object] = {"provider": provider}
            path = f"{base}/flows/{parent}/executions/execution"
        else:
            body = {"alias": subflow, "type": "basic-flow", "provider": "registration-page-form"}
            path = f"{base}/flows/{parent}/executions/flow"
        admin.http.post(path, json=body).raise_for_status()

    add(BROWSER_FLOW, "auth-cookie")
    add(BROWSER_FLOW, subflow="utinix levels")
    for level, authenticator, _ in LEVELS:
        add("utinix levels", subflow=f"utinix level {level}")
        add(f"utinix level {level}", "conditional-level-of-authentication")
        add(f"utinix level {level}", authenticator)

    level_of: dict[str, int] = {}
    for step in admin.http.get(f"{base}/flows/{BROWSER_FLOW}/executions").json():
        name = step.get("displayName", "")
        if step.get("authenticationFlow"):
            requirement = "CONDITIONAL" if name.startswith("utinix level ") else "ALTERNATIVE"
            if name.startswith("utinix level "):
                level_of["current"] = int(name.rsplit(" ", 1)[1])
        elif step.get("providerId") == "auth-cookie":
            requirement = "ALTERNATIVE"
        else:
            requirement = "REQUIRED"
        if step.get("providerId") == "conditional-level-of-authentication":
            level = level_of["current"]
            admin.http.post(
                f"{base}/executions/{step['id']}/config",
                json={"alias": f"utinix loa {level}",
                      "config": {"loa-condition-level": str(level),
                                 "loa-max-age": LEVELS[level - 1][2]}},
            ).raise_for_status()  # fmt: skip
        admin.http.put(
            f"{base}/flows/{BROWSER_FLOW}/executions",
            json={**step, "requirement": requirement},
        ).raise_for_status()
    admin.http.put(f"/{REALM}", json={"browserFlow": BROWSER_FLOW}).raise_for_status()


def _groups(admin: Admin, names: list[str]) -> None:
    existing = {g["name"] for g in admin.http.get(f"/{REALM}/groups", params={"max": 500}).json()}
    for name in names:
        if name not in existing:
            admin.http.post(f"/{REALM}/groups", json={"name": name}).raise_for_status()


def _users(admin: Admin) -> None:
    names = _staff_names([u.employee_id for u in USERS])
    for user in USERS:
        display = names.get(user.employee_id, user.username.replace("-", " ").title())
        first, _, last = display.partition(" ")
        body: dict[str, object] = {
            "username": user.username,
            "enabled": True,
            "firstName": first,
            "lastName": last or first,
            "email": f"{user.username}@utinix-dev.invalid",
            "emailVerified": True,
            "attributes": {"employee_id": [user.employee_id]},
            "groups": [f"/{g}" for g in user.groups],
            "credentials": [{"type": "password", "value": password(user.username),
                             "temporary": False}],
            "requiredActions": [],
        }  # fmt: skip
        found = admin.http.get(
            f"/{REALM}/users", params={"username": user.username, "exact": "true"}
        ).json()
        for old in found:  # rebuild: groups and password always match this file
            admin.http.delete(f"/{REALM}/users/{old['id']}").raise_for_status()
        admin.http.post(f"/{REALM}/users", json=body).raise_for_status()


def cmd_up() -> None:
    lan_proxy.cmd_up()  # Keycloak's public address is on the proxy
    _start_container()
    _wait_ready()
    admin = Admin()
    _realm(admin)
    _client(admin)
    _levels_flow(admin)
    _groups(admin, _directory_groups())
    _users(admin)
    sys.stdout.write(
        f"Keycloak ready: {ISSUER} (admin console {lan_proxy.KEYCLOAK_URL}/admin, user admin)\n"
        f"test users: {', '.join(u.username for u in USERS)}\n"
        "restart the API so it signs in through Keycloak: cli/utinix chat restart\n"
    )


def cmd_down() -> None:
    _docker("rm", "-f", CONTAINER, check=False)
    sys.stdout.write(f"{CONTAINER} removed\n")


def is_up() -> bool:
    try:
        return httpx.get(LOCAL_DISCOVERY, timeout=3).is_success
    except httpx.HTTPError:
        return False


def cmd_status() -> None:
    sys.stdout.write(f"keycloak {'up' if is_up() else 'down'} ({ISSUER})\n")
    for user in USERS:
        sys.stdout.write(f"  {user.username:17} {user.employee_id}  {', '.join(user.groups)}\n")


# --- CLI sign-in: the real browser flow, with cookies handled by hand ------------------------
# httpx (like any cookie jar) will not send a Secure cookie over plain http, and the API's
# cookies are Secure. This script talks to the API on 127.0.0.1, so it carries them itself;
# Keycloak's login page is on the LAN proxy (HTTPS, the proxy's own CA).


@dataclass(frozen=True)
class Session:
    cookie: str  # value of __Host-utinix_session
    csrf: str  # value of __Host-utinix_csrf

    def headers(self, *, mutating: bool = False) -> dict[str, str]:
        found = {"Cookie": f"{SESSION_COOKIE}={self.cookie}"}
        if mutating:
            found["X-CSRF-Token"] = self.csrf
        return found


def _set_cookies(response: httpx.Response) -> dict[str, str]:
    found: dict[str, str] = {}
    for header in response.headers.get_list("set-cookie"):
        name, _, rest = header.partition("=")
        found[name.strip()] = rest.split(";", 1)[0]
    return found


def sign_in(username: str) -> Session:
    """Sign in as a test user through /auth/login, Keycloak's form and /auth/callback."""
    if username not in {u.username for u in USERS}:
        sys.exit(f"unknown test user {username}; one of: {', '.join(u.username for u in USERS)}")
    with (
        httpx.Client(timeout=20) as api,
        httpx.Client(timeout=20, verify=lan_proxy.ssl_context()) as idp,
    ):
        start = api.get(f"{API_URL}/auth/login")
        if start.status_code != 302:
            sys.exit(f"the API did not start a sign-in (HTTP {start.status_code}): is Keystone on? "
                     "`cli/utinix keystone up`, then `cli/utinix chat restart`")  # fmt: skip
        login_cookie = _set_cookies(start)[LOGIN_COOKIE]
        page = idp.get(start.headers["location"])
        # Keycloak's own cookies are Secure too: carry them by hand as well.
        kc_cookies = "; ".join(f"{k}={v}" for k, v in _set_cookies(page).items())
        action = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text)
        if action is None:
            sys.exit(f"no login form at Keycloak (HTTP {page.status_code})")
        done = idp.post(
            html.unescape(action.group(1)),
            data={"username": username, "password": password(username), "credentialId": ""},
            headers={"Cookie": kc_cookies},
        )
        target = done.headers.get("location", "")
        if done.status_code != 302 or not target.startswith(REDIRECT_URI):
            sys.exit(f"Keycloak did not accept the sign-in (HTTP {done.status_code})")
        query = {k: v[0] for k, v in parse_qs(urlparse(target).query).items()}
        callback = api.get(
            f"{API_URL}/auth/callback",
            params={"code": query.get("code", ""), "state": query.get("state", "")},
            headers={"Cookie": f"{LOGIN_COOKIE}={login_cookie}"},
        )
        if callback.status_code != 200:
            sys.exit(f"the API refused the sign-in: HTTP {callback.status_code} {callback.text}")
        cookies = _set_cookies(callback)
        return Session(cookies[SESSION_COOKIE], cookies[CSRF_COOKIE])


def cmd_login(username: str) -> None:
    session = sign_in(username)
    me = httpx.get(f"{API_URL}/api/v1/me", headers=session.headers(), timeout=10)
    body = me.json()
    sys.stdout.write(
        f"signed in as {username}: user {body['user']['id']}, role {body['user']['role']}\n"
        f"  groups {', '.join(body['flags']['groups'])}\n"
        f"  roles  {', '.join(body['flags']['roles']) or '-'}\n"
    )


def api_env() -> dict[str, str]:
    """The API's Keystone settings, when Keycloak is set up; else empty (dev identity)."""
    if not (RUNTIME / CLIENT_SECRET).exists() or not is_up():
        return {}
    return {
        "UTINIX_OIDC_ISSUER": ISSUER,
        "UTINIX_OIDC_CLIENT_ID": CLIENT_ID,
        "UTINIX_OIDC_CLIENT_SECRET_FILE": str(RUNTIME / CLIENT_SECRET),
        "UTINIX_OIDC_REDIRECT_URI": ",".join(REDIRECT_URIS),
        "SSL_CERT_FILE": str(lan_proxy.ca_file()),  # the issuer is behind the LAN proxy
        "UTINIX_OIDC_SUBJECT_CLAIM": "employee_id",
        "UTINIX_ORG_ID": str(ORG_ID),
        # The dev realm signs in with a password only, so `chat ask --as` keeps working. The
        # console still needs a second factor (AD-SH-01): set one up at the first sign-in.
        "UTINIX_WORKSPACE_MIN_LEVEL": "pwd",
        # Admin roles need a security key (AD-US-17); the dev realm has none to offer.
        "UTINIX_ADMIN_MIN_LEVEL": "pwd",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("up")
    sub.add_parser("down")
    sub.add_parser("status")
    login = sub.add_parser("login")
    login.add_argument("user")
    args = parser.parse_args()
    if args.cmd == "up":
        cmd_up()
    elif args.cmd == "down":
        cmd_down()
    elif args.cmd == "status":
        cmd_status()
    else:
        cmd_login(args.user)


if __name__ == "__main__":
    main()
