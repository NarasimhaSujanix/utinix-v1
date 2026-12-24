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

## Switch (API process env)

| Variable | Meaning |
| --- | --- |
| `UTINIX_GATEWAY_ENGINE` | `vllm` (default, direct) or `litellm`. Anything else fails start-up. |
| `UTINIX_LITELLM_PROXY_URL` | Proxy URL, default `http://127.0.0.1:4000` |
| `UTINIX_LITELLM_KEY` | Required with `litellm`; same value as the proxy's `LITELLM_MASTER_KEY` |

With `litellm`, only the `reason` server is pointed at the proxy, and Cortex sends the key to the
proxy's origin only (`VLLMCortex(proxy_auth=...)`). Start-up fails if the key is missing, or if an
operator already set `UTINIX_CORTEX_URL_REASON` to something else. Rollback: unset the engine.

## Run (local)

```sh
cd deploy/litellm
cp .env.example .env          # set LITELLM_MASTER_KEY; gitignored, never commit
docker compose up -d
curl -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://127.0.0.1:4000/v1/models   # -> reason
```

## Sovereign settings (in this directory)

- `telemetry: false`, `turn_off_message_logging: true`, empty callbacks; `LITELLM_LOCAL_MODEL_COST_MAP=True`.
- `model_list` is the local vLLM only; no provider keys. **No database.**
- Port bound to `127.0.0.1`; master key required; `--num_workers 1` (limits are in memory).
- `mem_limit: 1536m`, budgeted as `tenants.litellm` in the catalogue.
- No `litellm` import anywhere (import-linter `no-litellm-import`, which also covers `utinix_server`).

## Gates before the switch goes on

ADR 0027 accepted by the leads, then the items in #521: image mirrored and digest-pinned, egress
blocked, read-only root and non-root user, vLLM's chat port reachable from the proxy only, and the
Spark parity runs (stream cut, reasoning tokens, TTFT).

## Smoke

Against a recording vLLM stub (`stub_openai_server.py`); results are in PR #522.

```sh
cd backend
uv run uvicorn --app-dir ../deploy/litellm stub_openai_server:app --port 18000 &
set -a; . ../deploy/litellm/.env; set +a
uv run python ../deploy/litellm/smoke.py              # pass-through, usage, logs, key, error path
uv run python ../deploy/litellm/smoke.py concurrency  # stub started with SLEEP_S=3
uv run python ../deploy/litellm/smoke.py disconnect   # stub started with CHUNK_SLEEP_S=2
```
