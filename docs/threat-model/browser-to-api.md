# Threat model: browser to API (sign-in and session)

- Boundary: a staff member's browser, the Utinix API acting as a backend-for-frontend (BFF), and
  Keycloak as the identity provider.
- Owners: Keystone (Rajesh) with Shield + Proof (Karthick). Status: **draft for review**, P0.
- Decision record: [ADR 0011](../adr/0011-keycloak-oidc-pkce-bff-session.md). Invariants: I-1, I-2,
  I-3, I-10, I-11.
- "In review" below means the mitigation is in an open Keystone PR, not yet in `main`.

## What crosses the boundary

| Flow | Carries | Trust |
|---|---|---|
| Browser → `/auth/login` | `return_to`, `app`, `level` (query); Host or X-Forwarded-Host header | Untrusted |
| Browser → Keycloak login page | Username, password, authenticator code, security key | Keycloak's own page |
| Keycloak → browser → `/auth/callback` | `code`, `state` (query); login-state cookie | Untrusted until checked |
| API → Keycloak token endpoint | Code, PKCE verifier, client secret; returns ID token | Back channel the API opens |
| Browser → every route | Session cookie; `X-CSRF-Token` on mutations | Untrusted until resolved |
| API → Vault `identity.*` functions | Session hash; returns user, groups, roles | Trusted (database role) |

Assets: the session (who the caller is), the user's groups and roles (what they may read; I-5),
admin roles (what they may change), the client secret and login-state key, and the sign-in audit
trail.

## Threats (STRIDE)

| # | Threat | Mitigation | Where | Status |
|---|---|---|---|---|
| S1 | Steal the session from page script (XSS) | Session cookie is `__Host-`, HttpOnly, Secure, SameSite=Strict; the browser never gets a provider token (I-3) | `api/auth.py`; `test_keystone.py` cookie and token tests | Done |
| S2 | Guess a session id | 256 random bits (I-10 floor is 128); only its sha256 is stored | `internal/oidc.py` `new_secret`; migration 0014 | Done |
| S3 | Session fixation | A new id is issued at every sign-in; sign-out ends the row | `service.py`; sign-out test | Done |
| S4 | Replay a stolen code, or inject one (login CSRF) | `state` must match the HMAC-signed, 10-minute login cookie bound to this browser; PKCE S256; nonce in the ID token | `internal/oidc.py` `LoginState`, `verify_id_token` | Done |
| S5 | Forge an ID token | Claims are checked (issuer, audience, azp, expiry, issue time, nonce). The **signature is not**, by OIDC Core 3.1.3.7(6), because the token comes over the API's own back channel | ADR 0011 decision 2 | **Accepted for P0**; JWKS check when the token endpoint is reached over a network (switch trigger) |
| S6 | Sign in with a password alone where a second factor is required | The API asks Keycloak for the level (`acr_values`) and refuses an ID token whose `acr` is weaker or missing | `service.py`; `test_keystone_levels.py` | Done (#183) |
| S7 | Use an admin role from a stolen password | Admin roles hold only after a security-key sign-in; admin routes need a console session | `access.py` `split_roles`; `require_permission`; Keycloak level-3 step (#275) | Done (#184, #275); tested with a virtual key (O7) |
| S8 | Change the app or level part of a session id | The database keys the session by the hash of the whole id | `service.py` `_attributes`; forged-id test | Done (#183) |
| T1 | Tamper with the login-state cookie | HMAC-SHA256 with a per-deployment key of at least 32 bytes; constant-time compare | `LoginState.open`; tamper test | Done |
| T2 | Send the sign-in to an attacker's callback | The callback is chosen only from configured URLs, by the Host or X-Forwarded-Host header, and repeated at the code exchange | `KeystoneConfig.redirect_for`; LAN-origin tests | Done |
| T3 | Open redirect after sign-in through `return_to` | One leading `/`, no scheme, host, backslash or control characters; HTML-escaped on the landing page | `safe_return_to`; parametrized test | Done |
| T4 | Claim another user id, group or role in a body, query or header (I-2) | Identity comes only from the resolved session | `authenticate()`; `test_identity_in_the_query_or_a_header_is_ignored` | Done |
| T5 | Cross-site request on a mutating route | SameSite=Strict, plus the CSRF token echoed in `X-CSRF-Token` and checked against its stored hash | `authenticate()`; CSRF test | Done |
| R1 | Deny having signed in or out | Audit events `auth.sign_in.completed`, `auth.sign_in.refused` and `auth.sign_out`, with codes and the keyed user hash only (I-1, I-11). A row needs a real event: a sign-out needs a live session, a refusal needs the login cookie of a sign-in started here (#432) | `api/auth.py` `_audit`, `_refused`; `test_keystone_audit.py` | Done (#278, #558) |
| I1 | Leak names, emails or tokens in logs (I-1) | Log events carry codes only; the provider's error text is not echoed | `api/auth.py`; provider-error test | Done |
| I2 | Leak the client secret or state key through the admin API | `GET /admin/v1/directory` returns no secret (tested) | `api/auth.py` | Done (#277) |
| I3 | Leak another user's session list | The API login has no grant on `identity.session`; three SECURITY DEFINER functions return only the caller's | Migration 0014 | Done |
| D1 | Flood `/auth/login` or `/auth/callback` | Keycloak's brute-force protection guards the password form. The API itself does not rate-limit `/auth/*` | Dev realm `bruteForceProtected` | **Open** (O3) |
| D2 | Pile up sessions | Absolute expiry 8 h; idle sign-out per app (console 30 min, workspace 8 h) | Migration 0014; `AppPolicy` | Done (#183) |
| E1 | Keep access after being suspended | Every request resolves the session in the database, which refuses an inactive user and reads live roles | Migration 0014 `resolve_session` | Done |
| E2 | Gain a group from a made-up claim | Groups come only from the directory claim, mapped to groups Utinix knows; local groups are never set from a claim | Migration 0014; groups test | Done |
| E3 | Do admin work from a chat session | `require_permission` answers 403 `console_sign_in_required` | `api/auth.py` | Done (#184); existing ingestion routes still use role checks |

## Open items

| # | Item | Owner | Why it matters |
|---|---|---|---|
| O1 | Security headers on the API's HTML and the web apps: `Content-Security-Policy` with `frame-ancestors 'none'`, `Referrer-Policy: no-referrer` | Converse (Ajith, Joel) and Bedrock for the proxy | XSS cannot read the session cookie, but it can still act as the user; a CSP narrows that. The callback landing page can be framed today |
| O2 | ~~Check `Origin` on mutating requests as well as the CSRF token~~ Done (#283) | Keystone (Rajesh) | Defence in depth if the CSRF cookie is ever readable cross-site |
| O3 | Rate-limit `/auth/login` and `/auth/callback` per client address | Keystone with Bedrock | D1. Also R1: `/auth/login` gives anyone a valid login cookie, so a script can write refusal rows without limit; clearing the cookie would not stop it, because the script keeps its own copy (#432) |
| O4 | Verify the ID token signature with JWKS | Keystone | S5; required before Keycloak runs off the API's host |
| O5 | End the Keycloak session at sign-out by default | Converse (follow `logout_url`) | Signing out of Utinix leaves the Keycloak session alive on a shared machine |
| O6 | Playwright check that no token or HR data is in `localStorage`, `sessionStorage` or a readable cookie. Done for the chat app with its mock sign-in (#498); still to do: a real Keystone sign-in, and the admin console | Keystone with Converse chat (Ajith) | I-3 needs a browser-level test, not only the API test |
| O7 | ~~Test the security-key sign-in with a real or virtual key~~ Done 2026-12-18 with a virtual key: first sign-in registers it, the next uses it, both `acr=phr` (#275). Still to do once: a physical key on the Spark | Keystone | S7 end to end |
| O8 | ~~The chat profile page lets users change their own Department~~ Done (#274, #280) | Converse chat (Ajith) | Department is identity and must come from the directory (I-2) |

## Out of scope here

API to Vault, API to model servers, connectors and the IT/OT boundary have their own documents.
Keycloak's own hardening (admin console exposure, realm export, upgrades) belongs to Bedrock's
deployment runbook once Keycloak runs outside a dev container.
