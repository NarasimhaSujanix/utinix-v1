# 0011. Keycloak, OIDC code + PKCE, and a server-side BFF session

- Status: Proposed
- Date: 2026-12-17
- Owner: Keystone (Rajesh)
- Reviewers: leads, shield-proof, converse-chat, converse-admin, vault

## Context

Every answer is scoped by who is asking: retrieval filters chunks by the caller's groups in SQL
(I-5), and admin routes need roles (AD-US-17). Identity must come only from a verified session
(I-2), and the browser must hold no token (I-3). The utility brings AD/LDAP; plan 01 puts
Keycloak in front of it so Utinix speaks one protocol (OIDC) whatever the directory is. P0 runs
as local processes on Spark A (ADR 0003), with one organisation and one identity provider
(AD-US-28).

## Decision

Keycloak brokers sign-in; the API is a backend-for-frontend.

1. **Flow.** OIDC authorization code with PKCE S256, a confidential client (`utinix-api`), state
   and nonce. The verifier, state, nonce and `return_to` are sealed in a 10-minute HMAC-signed,
   HttpOnly, SameSite=Lax cookie (`__Host-utinix_login`), so a code can only complete in the
   browser that started it.
2. **Token handling.** The API trades the code for tokens over its own back channel, checks the
   ID token's claims (issuer, audience, `azp`, expiry, issue time, nonce) and drops every token.
   The signature is not verified, as OIDC Core 3.1.3.7 (6) permits for a token received directly
   from the token endpoint over TLS or, in P0, on the same host.
3. **Session.** A random 256-bit session id goes to the browser in `__Host-utinix_session`
   (HttpOnly, Secure, SameSite=Strict, Path=/). Vault keeps only its sha256 in `identity.session`
   (migration 0014) with an absolute expiry (8 h) and an idle timeout set per app (decision 12).
   The API login has no grant on the table; it calls three SECURITY DEFINER functions owned by a
   NOLOGIN role, under row-level security.
4. **Identity on each request.** `identity.resolve_session` returns the user, the directory
   groups and the live role grants. Groups come only from the directory claim; names Utinix does
   not know map to nothing, and local groups are never set from a claim. The subject is the
   claim named by `UTINIX_OIDC_SUBJECT_CLAIM` (the employee id in dev), so a sign-in finds the
   staff record the directory sync created.
5. **CSRF.** Every POST, PUT, PATCH and DELETE must echo the session's CSRF token (cookie
   `__Host-utinix_csrf`, readable by the page) in `X-CSRF-Token`, checked against its stored
   hash. SameSite=Strict is the first line; the token is the second.
6. **Callback.** The callback answers with a small page that moves on to `return_to` instead of
   a 302, so that the next request is a same-site navigation and the Strict cookie goes with it.
7. **Walls.** Keystone (domain) imports no HTTP client: the OIDC client lives in `relay`
   (`relay/oidc.py`) and is injected by the composition root.
8. **Groups by their full directory path (#83, I-5).** Keystone keeps each group claim as its
   full path (`/north/billing`), and `identity.sign_in` matches it against
   `user_group.external_id`, which the directory sync fills with the same path. `user_group.name`
   stays the label retrieval audiences use and is unique per organisation, so the sync gives
   `/north/billing` and `/south/billing` distinct names. Two branches' groups with the same leaf
   are never one group. Rollout: a Vault migration matches full paths and still accepts bare
   leaf names; Keystone then sends full paths; a later Vault migration drops the leaf names.
9. **Revocation reaches the next request (#83).** `identity.resolve_session` re-reads the
   user's memberships and status on every request, so a change to those rows applies at once.
   A Keystone directory sync job (`keystone/directory.py`) looks up everyone with a live session
   in Keycloak at each interval, through Vault SECURITY DEFINER functions: it replaces their
   directory groups, and ends the sessions of anyone disabled or gone. It never writes
   `app_user.status`, which would keep them out after Keycloak enables them again. A change in AD
   arrives within the interval plus the lifetime of Keycloak's user cache. An unreadable or
   duplicate record is passed over; five failures in a row end the run and sign nobody out. With
   LDAP down Keycloak may call people disabled or leave out their groups, so an LDAP person's
   answer counts only if their `credentials` can be read too: that is a 500 while LDAP is down,
   which Keycloak does not document, so check it at each upgrade and once on the real AD. If more
   than three people and more than a fifth of those read look gone, nobody is signed out and
   `held` is logged. This guards against a wrong setting, but also keeps real leavers in until
   their session ends (up to 8 h): check the settings, then end those sessions by hand. The job
   must stay off until `external_id` holds full paths, or everyone loses their directory groups.
   It reads the Admin API (`relay/keycloak_directory.py`) as a service account that holds only
   `view-users`, with `kc-admin-api` as a default client scope (Keycloak 26.8.2 and later refuse
   it otherwise). Until the job runs, the rows change only at sign-in.
10. **Sign-in levels (AD-SH-01).** A sign-in proves one of three levels: `pwd` (password), `mfa`
    (password and an authenticator code) or `phr` (a security key or passkey). `/auth/login`
    asks the provider for the level the app needs (`acr_values`; `max_age=0` for `phr`, so the
    key is proved at every sign-in) and the callback checks the ID token's `acr` claim. A sign-in
    weaker than asked, or with no `acr`, is refused with `stronger_sign_in_required` (401); an
    app whose minimum is `pwd` accepts any.
11. **Step-up.** `level` on `/auth/login` asks for more than the app's minimum and never for
    less; the console uses it to reach `phr` (decision 13).
12. **One session per app, each with its own idle sign-out.** `/auth/login?app=` names the app:

    | App | Idle sign-out | Weakest sign-in |
    |---|---|---|
    | `workspace` (the chat) | 8 h | `pwd` |
    | `console` (the admin console) | 30 min | `mfa`; `pwd` is refused at start-up |

    Both end at the absolute 8 h. This departs from plan 03's single 30-minute idle timeout:
    staff keep the chat open through a shift, while the console, where policy and access change,
    keeps 30 minutes (Rajesh, 2026-12-17). The idle timeout already travels with each sign-in to
    `identity.sign_in`, so there is no migration. The session id ends in `~<app>~<level>`; Vault
    keeps the hash of the whole id, so neither part can be changed without losing the session.
    Settings: `UTINIX_{WORKSPACE,CONSOLE}_IDLE_MINUTES` and `_MIN_LEVEL`.

    The chat's weakest sign-in is `pwd`: staff sign in to the chat with their password alone,
    and only the admin console asks for an authenticator code (lead's decision, 2026-12-31; it
    was `mfa`). Chat answers stay limited by the person's groups in the retrieval SQL (I-5), and
    the chat has no write or admin actions. `UTINIX_WORKSPACE_MIN_LEVEL=mfa` brings the code back.
13. **Roles and permissions (AD-US-17).** The six roles of migration 0004 allow the admin
    console prototype's seven permissions (`utinix.keystone.access.ROLE_PERMISSIONS`; members
    hold no role, and platform admins do not read the audit log). `platform_admin` and
    `security_admin` hold only after a `phr` sign-in (`UTINIX_ADMIN_MIN_LEVEL`); below it they
    are withheld, not lost, and `/api/v1/me` lists them in `flags.withheld_roles` so the console
    can offer the step-up. Admin routes use `require_permission`, which also needs a `console`
    session (403 `console_sign_in_required` otherwise).
14. **Mobile.** The utility's staff mobile app is out of scope for P0; when it comes it signs in
    through the same BFF, as a third app with its own policy.

## Alternatives considered

| Option | Why not |
|---|---|
| Tokens in the browser (SPA + PKCE, bearer calls) | Breaks I-3; any XSS reads the token. |
| Stateless session (signed or encrypted cookie holding claims) | Cannot be revoked; a suspended user keeps access until expiry; groups go stale. |
| Verify the ID token signature with JWKS now | Adds key fetching and rotation handling for a channel the API already authenticates. It is the next step once the token endpoint is reached across a network. |
| Authelia / Zitadel / Ory | Keycloak is what the plan names, brokers AD/LDAP directly and has an Operator for k3s later; licence (Apache-2.0) passes ADR 0002. |
| A session table the API reads directly | The API login could then list every live session; the functions return only the caller's. |
| Trust Keycloak to enforce MFA, without checking `acr` | A realm change or a reused cookie would open an admin session silently; the check costs one claim. |
| Match groups on the last path segment (today's P0 code) | `/north/billing` and `/south/billing` become one group, so each branch reads the other's documents (I-5). |
| Re-read the directory from Keycloak on every request | A network call on every request, and Keycloak down would stop every page; the sync job and `resolve_session` give the same result within one interval. |
| Sync every directory user, and mark missing ones `left` | Reads the whole directory each interval, and one wrong filter would lock everyone out until an admin repairs each account; ending sessions lets them sign in again. |
| One idle timeout for every app (plan 03: 30 min) | Signs chat users out mid-shift; the console keeps the short one. |
| App and level in new `identity.session` columns | Needs a migration and new function arguments for values the hashed session id already carries unforgeably. |
| Drop admin roles below a security key | The console could not tell "not an admin" from "an admin who must step up". |

## Switch trigger

- The token endpoint is reached over a network (k3s, Spark B, or a hosted IdP): verify the ID
  token signature against JWKS before anything else.
- P3 needs calls to other APIs as the user: revisit with token exchange (RFC 8693).
- Session lookups show in the API's p95 (one indexed function call per request today).

## Consequences

- Every route takes its caller from `utinix.api.auth.authenticate`; the dev principal remains
  only for when no issuer is configured.
- Ingestion routes need `knowledge_owner` or `platform_admin` (auditors may read), and the job
  store is scoped to the caller's organisation and roles, so row-level security checks the
  caller.
- The web apps must send `X-CSRF-Token` on mutations and handle 401 by going to `/auth/login`.
- Signing out ends the Utinix session; the Keycloak session ends only if the page follows the
  returned `logout_url`.
- One API may be reached on several origins (in P0 dev, a LAN proxy gives each web app its own
  HTTPS origin). `UTINIX_OIDC_REDIRECT_URI` lists one callback per origin; the sign-in uses the
  one whose host matches the request's Host header (else the first), seals it in the login
  cookie and repeats it in the code exchange. Keycloak's browser-facing address is the LAN
  proxy; the API reaches it there over TLS on the same host, trusting the proxy's local CA.
- Dev Keycloak (`cli/utinix keystone up`) is a disposable container: `up` rebuilds the realm,
  client, sign-in levels flow (decision 10) and test users every time. The dev API runs with
  `UTINIX_ADMIN_MIN_LEVEL=pwd`, so the CLI's password sign-in also holds admin roles;
  production keeps the default (`phr`). The chat needs only a password everywhere (decision 12).
- The admin console signs in with `app=console`, shows pages by `flags.permissions` and offers
  `level=phr` when `flags.withheld_roles` is not empty. The chat signs in with `app=workspace`
  (the default).
- Admins need a security key registered in Keycloak before their admin roles hold.
- Until the directory sync job runs (decision 9), a user removed in the directory keeps
  access until their session ends: up to the 8 h absolute expiry. A shorter workspace
  session (2 h) is proposed in #83 as a stopgap and needs the leads' agreement.
