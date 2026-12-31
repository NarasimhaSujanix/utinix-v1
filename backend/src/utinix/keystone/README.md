# Keystone (`backend/src/utinix/keystone`)

Owner: **Rajesh** · Team: `@SujanixPvtLtd/keystone` · Co-owns `audit/` and `docs/threat-model/`

Answers "who is this user, and which groups are they in?" Everything downstream trusts only what
Keystone returns. Keycloak brokers the utility's AD/LDAP (run via its Operator once k3s is in place, later;
ADR 0003); the browser never sees a token: the API is a backend-for-frontend with an HttpOnly
session cookie.

## Status (P0, 2026-12-28)

Built: sign-in with OIDC code + PKCE through Keycloak, server-side sessions (migration 0014),
`authenticate()` for every route, CSRF on mutations, role checks on the ingestion routes, test
users per group. Sign-in levels with step-up (AD-SH-01), one session per app with its own idle
sign-out, and the role-permission table with admin roles withheld below a security key
(AD-US-17): ADR 0011 decisions 10-13. Decision record: [ADR 0011](../../../../docs/adr/0011-keycloak-oidc-pkce-bff-session.md).

| Piece | Where |
|---|---|
| `Principal`, `KeystoneConfig`, `OidcClient` port | `ports.py` |
| sign-in, session, sign-out | `service.py` |
| PKCE, login-state cookie, ID token checks | `internal/oidc.py` |
| sign-in levels, apps, roles and permissions | `access.py` |
| fakes (`FakeOidcProvider`) | `fakes.py`; `vault.fakes.FakeSessionStore` |
| routes `/auth/*`, `/api/v1/me`, `authenticate()`, `require_permission()` | `utinix/api/auth.py` |
| OIDC HTTP client | `utinix/relay/oidc.py` (only relay may import httpx) |
| sessions in Postgres | `utinix/vault/internal/identity.py`, migration 0014 |
| dev Keycloak, test users, CLI sign-in | `cli/keystone_dev.py` (`cli/utinix keystone up`) |

Test users (dev): `hr-staff`, `commercial-staff`, `hr-commercial` (both), `platform-admin`,
`knowledge-owner`. Passwords are random, in `~/.local/state/utinix-dev`.

Also built: read-only Directory & SSO settings (AD-US-28), sign-in and sign-out audit events
(SH-13, I-11), and the Origin check on mutations.

Still to do, and what each waits for:

| Item | Waits for |
|---|---|
| Full group paths, then the directory sync job (#83, ADR 0011 decisions 8-9) | Vault: the `sign_in` migration and `identity.sync_user` |
| Discovered endpoints must match the issuer; JWKS signature check (#81) | Relay's agreement; for JWKS, also a lead's (new dependency) |
| Per-address rate limit on `/auth/*` (threat model O3) | A decision with Bedrock: in the API or at the proxy |
| Console sign-in with `app=console`, sign-out and the security-key step-up (#570) | Converse admin |
| Browser storage check (I-3) for the admin console and a real sign-in (threat model O6) | Converse admin; the chat app's is done (#498) |
| A physical security key, and sign-in on Postgres, tested on the Spark | Access to Spark A |

## Where you work

- `keystone/`: OIDC authorization code + PKCE, BFF session, `current_user()`, group mapping.
- Keycloak realm config (exported, in `deploy/` with Bedrock; the folder for it is created when it lands).
- Never: accept a user id or group from a request body, query or header set by the client.

## Ports you offer

| Port | Used by |
|---|---|
| `current_user() -> Principal{user_id, groups, department}` (FastAPI dependency) | every API route |
| `require_permission(request, Permission.X)` for admin routes | Weave (api), Joel's admin API |
| `/auth/login?app=&level=`, `/auth/callback`, `/auth/logout` | Converse chat and admin |

## P0 scope

- **SH-13** SSO sign-in/out (backend); **AD-SH-01** console sign-in: MFA, FIDO2 for admins, 30-min idle
- **AD-US-17** Admin roles (seeded); **AD-US-28** Directory and SSO (one OIDC provider, group mapping)
- Cookie `__Host-utinix_session`: HttpOnly, Secure, SameSite=Strict; CSRF protection on mutations
- Test users per group: `hr-all-staff`, `commercial-staff`, one in both, one platform admin
- Groups come only from the directory sync; unknown groups map to nothing

## P0 build order

| Day | Build |
|---|---|
| 2 | Keycloak realm with groups claim; BFF login (PKCE), session cookie, `current_user()` |
| 3–4 | Role checks; test users per group; session expiry and idle timeout |
| 5–6 | Contract test: any `user_id` in body or query is ignored (I-2) |
| 8–9 | Threat model for browser → API with Kartick; Playwright storage check with Ajith (I-3) |

## Invariants you own

I-2 (identity only from the verified session), I-3 with the web team (no tokens in browser storage).

## Done for P0

The demo signs in a staff user and an admin through the utility SSO; a commercial-only user cannot see
HR content (leak suite 0); no token is readable from JavaScript.

## First tasks

1. ADR 0011: Keycloak, OIDC + PKCE, BFF session cookie (verify token exchange RFC 8693 support for P3).
2. `keystone/ports.py` with `Principal` resolution + a fake that other layers use in tests.
3. Ask the utility (via the PM) for an AD/LDAP service account; start with a local Keycloak user store.
