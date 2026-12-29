# 0033. The AI gateway for production: LiteLLM with its own database, Conduit as the control plane

- Status: Accepted (lead, 29 Dec 2026)
- Date: 2026-12-28
- Switch: `utinix litellm db on|off`, off by default. Owner Conduit (Dasharatha); removed when
  monthly budgets go live (#586).
- Owner: Conduit (Dasharatha) + Cortex/Forge (Lourdu Raju)
- Reviewers: leads, Vault (Indra), Keystone (Rajesh), Shield + Proof (Kartick)
- Amends: [0027](0027-conduit-gateway-on-litellm.md). It reverses "DB-less" there; the rest of
  0027 stands.
- Plan, phases and issues: tracking issue #576.

## Context

ADR 0027 put the LiteLLM proxy between Cortex and vLLM, with no database. That was enough for one
free local model. Three things changed:

- ADR 0030 adds Claude, which costs money. Nothing today stops a department from spending
  without limit.
- The product promises department budgets, cost per department and one API for department apps.
- The API holds the proxy's admin key. One leaked key controls the proxy.

A utility has departments with many users each. Budgets and reports are needed per user, per
department and for the whole organisation.

## Decision

1. **Two layers, one job each.** Conduit is the control plane: identity from the session (I-2),
   input limits, fair use per minute, the 32 permits, the audit row (I-1, I-11) and the tool gate.
   LiteLLM is the data plane: the model list, routing, department keys, monthly budgets and cost.
   Rule for new features: if it must know who the person is, or it is a compliance record, it is
   Conduit's. If it is about models, providers or money, it is LiteLLM's.
2. **LiteLLM gets its own Postgres database** (`deploy/litellm/docker-compose.db.yaml`). It is
   separate from Vault's database: LiteLLM creates about 130 tables of its own, and they never sit
   beside the audit tables. It is on the proxy's internal network, with no host port.
3. **One virtual key per department; no key per user.** A department is a LiteLLM team with a
   model list and a monthly budget. A department that may use outside models gets a second team
   with its own, smaller budget. A user is a LiteLLM end user: the HMAC of the user id that the
   audit row already carries, sent in the request's `user` field, with a monthly budget. No name
   or email enters LiteLLM.
4. **Two clocks.** Per minute stays in Conduit (reserve before, refund after, "retry in N s").
   Per month, in rupees, is LiteLLM's, beside the cost meter.
5. **Prices live in the Cortex catalogue** (`price`, rupees per million tokens) and are generated
   into the proxy config. Our own models get an internal price the lead sets.
6. **Budgets change only by four-eyes ChangeRequest** (I-9). A sync job applies approved values to
   LiteLLM and is the only holder of the admin key. The API holds department keys only.
7. **The audit row stays the record.** It gains `provider`, `cost` and `litellm_call_id`. LiteLLM's
   spend log is a second ledger; a nightly job compares the two by call id and alerts on any
   mismatch, which is how a call that went around Conduit is found.
8. **The proxy is pinned for every config:** no retries, no cooldown on a single server, no
   background health check, and a 360 s timeout above Conduit's 330 s backstop. Health is the
   readiness probe plus Conduit's circuit breaker. It is needed with or without the database, so
   it ships on its own as a P0 fix (`fix/576-pin-litellm-proxy`), not in this PR.
9. **No paid LiteLLM edition.** Points 1, 6 and 7 cover audit, sign-in and admin lock.

## What this PR builds, and what it leaves

| Built here (all off by default) | Left to the issues under #576 |
|---|---|
| `price` in the catalogue, generated into the config | The sync job for teams, keys and budgets |
| The database override and `utinix litellm db on\|off\|status` | Conduit sending the department key and user HMAC |
| Admin UI switch (`DISABLE_ADMIN_UI`; not yet proven, #581) | Audit row columns (a Vault migration) |
| | Policy-driven budgets, the nightly comparison, alerts |

Until the sync job exists, turning the database on changes nothing for users: the API still
sends the master key, and no team or budget exists.

## Evidence (Spark A, 28 Dec 2026, LiteLLM 1.112.1, throwaway containers beside the live proxy)

- The proxy starts with Postgres in our locked-down container (read-only, non-root, no internet):
  healthy in 18 s, 265 migrations applied. Postgres itself runs read-only, non-root, all
  capabilities dropped.
- A department key with a user id: answered; the reply carries the call id and model id. On a
  stream there is no cost header, so Conduit computes cost from tokens and the catalogue price.
- A department key is refused a model outside its list (403) and any admin action (401).
- A user over their budget is refused while another user in the same department is answered. A
  department over its budget is refused for every user.
- The spend log holds no question or answer text (0 rows matched; the columns are empty).
- With the pinned config, the proxy sent no prompt of its own in 5.5 minutes (before: one every
  5 minutes).

## Not proven

- `DISABLE_ADMIN_UI`: set in the compose file as LiteLLM documents, but the page was still served
  in our test. Without a database nobody can sign in to it. With one, the master key is its
  password, so the proxy must stay off the LAN (it is) and this must be closed in P1.
- Budgets across two proxies, key rotation and the proxy-wide monthly cap.
- A budget can overshoot by the calls in flight (seen: 0.000215 against a cap of 0.0002).

## Invariants

- **I-1:** the spend log keeps tokens and cost only; `STORE_PROMPTS_IN_SPEND_LOGS=False` and
  `turn_off_message_logging` are both set. A test fails if either is lost.
- **I-2:** unchanged. Conduit takes the user and department from the session and picks the key.
  LiteLLM's `user` field is a label for budgets, never an identity we trust.
- **I-9:** budgets are policy values; point 6.
- **I-11:** LiteLLM's database is on the same machine, in India. The 180-day record is the audit
  row, not the spend log.

## Alternatives

| Option | Why not |
|---|---|
| Stay without a database; build budgets and cost in Conduit | We would rewrite what LiteLLM already has, and still hold an admin key in the API |
| LiteLLM's tables inside Vault's database | 130 foreign tables beside the audit tables, migrated by a third-party image |
| A virtual key per user | Users never call LiteLLM, so the key protects nothing; end-user budgets give the same cap with no key to issue, rotate or revoke |
| Move all of Conduit into LiteLLM | Seven of Conduit's jobs have no LiteLLM feature, and I-1, I-2 and I-9 depend on it |
| LiteLLM's paid edition | Nothing in it is needed once points 1, 6 and 7 hold |

## Rollback

`utinix litellm db off`: the proxy runs without a database again. Its data stays in the volume
`utinix-litellm-db`. `utinix litellm off` still sends the API straight to vLLM.
