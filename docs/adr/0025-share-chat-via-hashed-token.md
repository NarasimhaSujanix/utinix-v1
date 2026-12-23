# ADR 0025 — Share a chat via a hashed token

Status: Proposed
Date: 2026-12-23
Owner: Weave (Madhan); Vault adapter: Vault (Indra)
Issue: #163
Invariant: **I-10**

## Context

A chat owner wants to show a chat to a colleague by a URL, without inviting them
to the workspace. The URL must carry the authority; the server must not keep
anything that lets it, or a dump of its tables, mint or recover the URL. The
sharer must be able to revoke it later.

I-10 states the hard rules:

- Share-link tokens carry **at least 128 bits of entropy**.
- Tokens are **stored hashed**; the plain token is returned once, on create.

Everything else — the lifetime, who can redeem it, what they see, when the audit
log is written — is decided here.

## Decision

1. **Token.** `secrets.token_urlsafe(32)` produces a 256-bit urlsafe-base64
   string (43 chars). The server returns it exactly once, in the `POST` response
   body. There is no retrieval path.
2. **Storage.** The `chat_shares` table stores `token_hash bytea` =
   `sha256(token.encode("utf-8"))`. The index is on the hash. A plain token is
   never logged, never sent to OTel, never put in an audit row (I-1).
3. **Keys.** `(chat_id, token_hash)` is unique; a row carries `created_by`,
   `created_at`, `revoked_at` and nullable `expires_at`.
4. **Revocation.** `revoke(chat_id)` sets `revoked_at = now()` on every live
   row for that chat. A revoked row is kept for the 180-day CERT-In window
   (I-11) with its hash intact — forensics can still prove which link was
   redeemed from the audit row, even after revocation.
5. **Who can create.** Owner only. The owner's `user_id` comes from the
   verified Keystone session, never from the request body (I-2). RLS as
   `utinix_api` keeps the mutation to the owner's rows; the server rejects a
   share by anyone else as 404, the same shape as an unknown chat id.
6. **Who can redeem.** Anyone with the token (unauth). The reader sees the
   chat's masked messages (I-6) and the citations' verified quotes; they do
   **not** see the owner's name, email, other chats, the attachment bytes, or
   the admin-only metadata (styleName, kindLabel, etc.). This is a read-only
   view — no reply, no feedback, no download of originals.
7. **Lifetime.** Default: no expiry. The owner may set `expires_at` on create;
   a `GET /s/{token}` after expiry behaves as revoked (404). The expiry is a
   boundary check in `resolve`; there is no sweeper job in this ADR.
8. **Rate.** The redeem endpoint rate-limits by token hash and by source IP at
   the BFF: 60/min each. A redeem that misses still costs one hash — `sha256`
   on the request, one indexed lookup, nothing else — so a scanner cannot drain
   a database.
9. **Audit.** One `utinix_audit` row per create (`chat_share.created`) and per
   revoke (`chat_share.revoked`), keyed by `chat_id` and `created_by`. The hash
   prefix (first 8 bytes, hex) goes in; the plain token never does.

## Why not a JWT

A JWT binds the authority to a signing secret the server must keep. Rotating the
secret breaks every live share; keeping it rotatable per-chat defeats the
purpose. A random token backed by a hash lookup has the same authority with no
server secret to manage, and revocation is a single UPDATE. The cost is a
database round-trip per redeem; at 60/min per token that is not a hot path.

## Why 256 bits, not the 128-bit floor

`token_urlsafe(32)` is a one-liner in Python's stdlib and gives 256 bits for the
same shape of URL. Floor rules exist so we do not slip below; the floor is the
wrong number to pick when the headroom is free.

## Consequences

- One new Vault table (`chat_shares`), one Vault port, one adapter.
- Two new Weave endpoints: `POST /api/v1/chats/{id}:share` (owner) and
  `GET /api/v1/s/{token}` (unauth, masked read).
- The admin console surfaces active shares per chat so a security review can
  see them (#229 children, later).
- Shield's output rails still apply on redemption: a chat whose messages were
  masked at ingest stays masked on share.

## Rollout

- **Step 1 (this PR):** ADR + `ShareRepository` port + `FakeShareRepository`
  + types + unit tests. No endpoint, no migration.
- **Step 2:** Postgres `chat_shares` migration, RLS, indices.
- **Step 3:** `PostgresShareRepository` implementation.
- **Step 4:** `POST /chats/{id}:share` endpoint, OpenAPI, BFF plumbing, audit.
- **Step 5:** `GET /s/{token}` endpoint, rate limit, redemption view.
- **Step 6:** Admin surface in the owner's chat list.

## Alternatives rejected

- **Signed cookie handed to the colleague.** Requires them to open it in a
  browser we control; the whole point is a plain URL in an email.
- **Keep the plain token, encrypt at rest.** Fails I-10: a key leak or a
  dump-then-decrypt lets any token be redeemed. The hash is the stronger
  guarantee.
- **Short-expiry only.** Many useful shares outlive a sprint. The expiry is
  the owner's choice, not a server policy. Revocation covers the "I changed my
  mind" case.
