# LiteLLM proxy (ADR 0027)

The LiteLLM proxy, run from its official image and never imported into our Python, **dispatches**
chat generation to local vLLM. Conduit stays in front and keeps identity, input limits, aliases,
per-user and per-department token buckets, the authoritative 32-concurrency permit, the circuit
breaker and the I-1 audit row. **Off by default**: nothing changes until the switch below is set.

```text
Weave → Conduit → Cortex → [this proxy] → vLLM reason     (chat generation only)
Cortex → vLLM embed / rerank / guard                       (direct, never through the proxy)
```

## Config (generated)

`litellm-config.yaml` is generated from `deploy/cortex/catalogue.yaml`. Never edit it by hand;
`tests/unit/test_litellm_config.py` fails if it drifts.

```sh
cd backend && uv run python -m utinix_server.litellm_config > ../deploy/litellm/litellm-config.yaml
```

## Pinned settings (29 Dec 2026)

The proxy must never do Conduit's jobs a second time, or do them before Conduit:

| Setting | Value | Why |
|---|---|---|
| `router_settings.num_retries` | 0 | A retry is a second load on vLLM, or a second bill at a provider |
| `router_settings.disable_cooldowns` | true | Measured on 1.112.1: one failed call parked the model and the next caller got a false 429. Conduit's circuit breaker does this job |
| `router_settings.timeout` | 360 s | Above Cortex's deadlines and Conduit's 330 s backstop, so ours always fire first |
| `general_settings.background_health_checks` | false | It sent a real prompt to every model every 5 minutes. Probe `/health/readiness`, never plain `/health` (that calls every model) |

`tests/unit/test_litellm_config.py` fails if any of these drift.

## Switch (API process env)

| Variable | Meaning |
| --- | --- |
| `UTINIX_GATEWAY_ENGINE` | `vllm` (default, direct) or `litellm`. Anything else fails start-up. |
| `UTINIX_LITELLM_PROXY_URL` | Proxy URL, default `http://172.30.27.10:4000` (its fixed internal address) |
| `UTINIX_LITELLM_KEY` | Required with `litellm`; same value as the proxy's `LITELLM_MASTER_KEY` |

With `litellm`, only the `reason` server is pointed at the proxy, and Cortex sends the key to the
proxy's origin only (`VLLMCortex(proxy_auth=...)`). Start-up fails if the key is missing, or if an
operator already set `UTINIX_CORTEX_URL_REASON` to something else. `cli/utinix` sets it to
`127.0.0.1:18000` today, so drop that line when turning the switch on. Rollback: unset the engine.

## Network (egress blocked, no sudo needed)

```text
utinix-api (host) ──► 172.30.27.10:4000  litellm      internal-only Docker network: no route out
                                         │
                                         ▼
                      172.30.27.1:18000  vllm-relay   Caddy in the host's network, on the gateway IP only
                                         │
                                         ▼
                      127.0.0.1:18000    vLLM reason  unchanged, localhost only
```

- `litellm` sits on an `internal: true` network. Calls to the internet, DNS, model providers
  and the LAN all fail. Docker can't publish ports from an internal network, so the proxy has no
  host port. Only this host reaches it, at `172.30.27.10:4000`.
- `vllm-relay` (Caddy, digest-pinned, read-only, non-root, no access log) is the proxy's only
  route to vLLM. It forwards `/v1/chat/completions`, `/v1/models` and `/health` only; anything
  else gets 404. It is not on the LAN.
- Both containers run as 65532 with a read-only root, `tmpfs` for `/tmp` only, all capabilities
  dropped and `no-new-privileges`.

## Run (local)

```sh
cd deploy/litellm
cp .env.example .env          # set LITELLM_MASTER_KEY; gitignored, never commit
docker compose up -d
curl -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://172.30.27.10:4000/v1/models   # -> reason
```

## Gates before the switch goes on

ADR 0027 is accepted. From #521, these are done and verified on Spark A (24 Dec 2026):
- the image is pinned by digest;
- egress is blocked;
- read-only root and non-root user;
- the proxy reaches vLLM only through the relay;
- the parity run passes (`parity_spark.py`, 7/7).

Still open:
- mirror the image into our registry and scan it;
- drop `UTINIX_CORTEX_URL_REASON` from `cli/utinix`, then set the switch.

## Parity on the real model (Spark A)

Light load: short answers, at most 10 at once. All 7 checks pass on 1.112.1:
- usage identical;
- reasoning tokens pass through (#264);
- strict JSON works;
- a client hang-up frees the vLLM slot;
- `VLLMCortex(proxy_auth)` answers swift, reason and draft;
- a cut stream raises `ModelUnavailable` on both paths;
- TTFT p50 is about 135 ms direct and 200–225 ms through the proxy (target under 3 s).

```sh
cd backend
LITELLM_MASTER_KEY=... uv run python ../deploy/litellm/parity_spark.py
```

## Smoke (recording stub)

Against a recording vLLM stub (`stub_openai_server.py`); results are in PR #522. Start the stub on a
free port and bring the proxy up with `FORGE_REASON_HOST_PORT` set to that port.

```sh
cd backend
uv run uvicorn --app-dir ../deploy/litellm stub_openai_server:app --port 18100 &
(cd ../deploy/litellm && FORGE_REASON_HOST_PORT=18100 docker compose up -d --force-recreate vllm-relay)
set -a; . ../deploy/litellm/.env; set +a
export STUB=http://127.0.0.1:18100
uv run python ../deploy/litellm/smoke.py              # pass-through, usage, logs, key, error path
uv run python ../deploy/litellm/smoke.py concurrency  # stub started with SLEEP_S=3
uv run python ../deploy/litellm/smoke.py disconnect   # stub started with CHUNK_SLEEP_S=2
```

## Claude in the model menu (ADR 0030)

Off by default. The default compose serves our own models only and has no way out. The override
adds the `claude` model (`litellm-config.claude.yaml`, generated with `--claude`), the Anthropic
key, and one way out: `anthropic-relay`, nginx in SNI-passthrough mode on `172.30.27.1:8443`,
which forwards `api.anthropic.com` and drops every other name. TLS stays end to end.

```sh
# once, by the lead (typed where nobody sees it; the file is never printed):
install -m 600 /dev/null ~/.local/state/utinix-dev/anthropic-api-key
read -rs KEY && printf '%s' "$KEY" > ~/.local/state/utinix-dev/anthropic-api-key && unset KEY

cli/utinix litellm claude on       # proxy with the override, API with UTINIX_CLAUDE=on
cli/utinix litellm claude status
cli/utinix litellm claude off      # back to local only; the relay is removed
```

Only a question a user asks with Claude picked goes to Anthropic. Every other question, and the
lane, rewrite and safety steps of a Claude question, stay on our models. The Conduit audit row
says `alias = claude` for each one that left.

## LiteLLM's own database (ADR 0033)

Off by default. The override adds `utinix-litellm-db`, a Postgres only for LiteLLM (teams,
department keys, budgets, spend log), on the same internal network, with no host port. It is not
Vault's database. The secrets are dev secrets the CLI creates (mode 600, never printed).

```sh
cli/utinix litellm db on        # proxy + its database; LiteLLM migrates its schema at start
cli/utinix litellm db status
cli/utinix litellm db off       # back to no database; the data stays in the volume
```

Until the teams-and-keys sync job lands, this changes nothing for users. Prices come from `price`
in `deploy/cortex/catalogue.yaml` (rupees per million tokens); none is set yet.


### Spend-log retention, backup and the restore drill (#585)

- **Retention.** The generated config sets `maximum_spend_logs_retention_period: 180d` (cleaned
  daily), the same 180 days as our request log (I-11), so the nightly audit-vs-spend comparison
  always finds both sides. It is open source (no licence check) and does nothing without the
  database. Checked on the pinned image: with the interval cut to 30 s, a spend row dated 200 days
  ago was deleted and a row from yesterday was kept.
- **Salt key.** `LITELLM_SALT_KEY` encrypts what LiteLLM stores about keys. Keep it with the
  backup secrets and never change it once keys exist: a dump restored under another key has
  unreadable keys.
- **Backup.** `cli/utinix litellm db backup [DIR]` writes `litellm-<UTC time>.dump` (`pg_dump -Fc`,
  mode 600, folder 700) and a `.sha256`, then prints the counts. It holds teams, department keys
  (encrypted), budgets and the spend log: tokens and cost, never prompts
  (`STORE_PROMPTS_IN_SPEND_LOGS=False`). Run it on the same schedule as our other databases;
  until the platform backup job exists, a nightly timer on the host.
- **Restore drill** (Spark A, before the first pilot):

  ```sh
  cli/utinix litellm db counts                 # 1. note teams, keys, budgets, spend
  cli/utinix litellm db backup /srv/backups/litellm
  # 2. simulate the loss on the drill box only, e.g. `litellm db off`, remove volume
  #    utinix-litellm-db, `litellm db on` (an empty database, migrated)
  cli/utinix litellm db restore /srv/backups/litellm/litellm-<time>.dump --yes
  cli/utinix litellm db counts                 # 3. the same numbers as step 1
  ```

  `restore` checks the `.sha256` and refuses without it (`--no-verify` restores an unchecked
  dump and says so), stops the proxy while the tables are replaced, restores in one
  transaction (a failure leaves the database as it was), and starts the proxy again. Tried
  locally on the pinned images: backup, a deleted team, key and spend, restore; the counts and the
  team's budget and key came back, read through the proxy itself.
- **Key rotation** every 90 days goes through the sync job (#577): it issues the new department
  key, Conduit switches to it, then the old key is deleted, so answers never stop. It is added
  when #577 lands.
