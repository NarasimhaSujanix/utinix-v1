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
   (migration 0014) with an absolute expiry (8 h) and an idle timeout (30 min). The API login
   has no grant on the table; it calls three SECURITY DEFINER functions owned by a NOLOGIN role,
   under row-level security.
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

## Alternatives considered

| Option | Why not |
|---|---|
| Tokens in the browser (SPA + PKCE, bearer calls) | Breaks I-3; any XSS reads the token. |
| Stateless session (signed or encrypted cookie holding claims) | Cannot be revoked; a suspended user keeps access until expiry; groups go stale. |
| Verify the ID token signature with JWKS now | Adds key fetching and rotation handling for a channel the API already authenticates. It is the next step once the token endpoint is reached across a network. |
| Authelia / Zitadel / Ory | Keycloak is what the plan names, brokers AD/LDAP directly and has an Operator for k3s later; licence (Apache-2.0) passes ADR 0002. |
| A session table the API reads directly | The API login could then list every live session; the functions return only the caller's. |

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
  client and test users every time. MFA and FIDO2 for admins (AD-SH-01) are Keycloak realm
  policy, to be set when the utility's directory is connected.
