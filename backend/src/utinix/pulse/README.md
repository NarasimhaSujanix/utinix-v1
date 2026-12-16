# Pulse (`backend/src/utinix/pulse`, `backend/src/utinix/audit`, `deploy/pulse`)

Owners: **Lourdu Raju, Indra** · Team: `@SujanixPvtLtd/pulse` · `audit/` co-owned with Keystone

Pulse watches the system and keeps the evidence. **Observability** (metrics, logs, traces) is for
debugging and never holds content. **Audit** is the system of record: one hash-chained, append-only
row per request with pseudonyms and hashes, never raw text.

## Where you work

- `pulse/`: logging setup (the only place `logging` is configured), metrics, OTel tracing with `NO_CONTENT`,
  the attribute allowlist (`attributes.py`). The `telemetry-only-pulse` wall makes this the only
  package that imports `opentelemetry` or `prometheus_client`.
- `audit/`: audit row builder, HMAC pseudonyms, hash chain. Rows are written through Vault's INSERT-only repository.
- `deploy/pulse/`: Docker Compose stack: OTel Collector, Prometheus, Alertmanager, Loki, Tempo,
  Grafana dashboards and alerts, node-exporter. Commands, ports and alert runbooks are in
  [deploy/pulse/README.md](../../../../deploy/pulse/README.md).

## Ports you offer

| Port | Used by |
|---|---|
| `logging.getLogger("utinix.<layer>")`; `log.info("<layer>.<event>", extra={...})` with constant event names and `extra` keys from `ALLOWED_KEYS`; anything else becomes `log.redacted` | everyone |
| `from utinix.pulse import span, record_span`: spans with allowlisted `gen_ai.*` + `utinix.*` attributes | Weave, Conduit, Cortex |
| `METRICS` (Prometheus counters and histograms); Cortex reports model calls through its `CallObserver` port | Weave, Conduit, Cortex |
| `audit.record(principal, question_hmac, doc_ids, scores, gate_version, outcome)` (to do) | Weave, Conduit |

```python
log = logging.getLogger("utinix.weave")
log.info("weave.answer", extra={"utinix.answer.outcome": "refused"})
```

## Running it

```bash
make pulse-up       # start the stack
make pulse-status   # container state + Prometheus targets
make pulse-check    # promtool config/rules/unit tests + collector config
make pulse-down     # stop; data volumes are kept
```

Local ports (127.0.0.1): Prometheus 19090, Alertmanager 19093, Loki 13100 (logs kept 180 days),
Tempo 13200 (traces kept 7 days). Grafana is open read-only to the office at
http://192.168.0.127:13000 (no login to view; editors log in). Dashboards: *Answers*, *Models*, *Box*.

## P0 scope

- **AD-MO-05** Audit log (180-day store); audit row: trace id, HMAC(user), groups, HMAC(question), language,
  route, doc/version/chunk ids and scores, model + prompt digests, rail verdicts, outcome, latency, tokens
- Writer role INSERT-only; each row carries the previous row's hash; head periodically signed
- OTel Collector → Prometheus, Loki, Tempo, Grafana (built). No GPU exporter: DCGM and nvidia-smi do
  not support GB10 unified memory; vLLM's own metrics cover the models
- **MemAvailable** alert below 34 GiB, critical below 30 GiB (built); TTFT, answers and refusals,
  citation checks on the Answers dashboard (built); per-rail flag rates once Shield's rails emit them
- NTP to NIC/NPL (`samay1.nic.in`, `time.nplindia.org`) with drift alert; time-sync and log-retention evidence
- Langfuse is deferred to P1 on Spark B, after masking (ADR 0010)

## P0 build order

| Day | Build |
|---|---|
| 1 | OTel Collector at NO_CONTENT; Prometheus, Loki, Tempo, Grafana, Alertmanager on Docker Compose (done) |
| 1 | Logger with the allowlist; seeded-canary test `tests/unit/pulse/test_no_content_canary.py` (done, I-1) |
| 1 | MemAvailable alert; NTP config and clock alerts (done; applying `chrony-utinix.conf` is a human step) |
| 6 | Audit rows (HMAC) via Vault |
| 7–9 | Log-retention evidence; dashboards for the demo |

## Invariants you own

I-1 (no user text, names, emails or tokens in logs or traces), I-11 with Bedrock (180-day logs in India, NTP).

## Done for P0

The demo's audit log shows pseudonymous rows with question hashes and no text; the canary scan finds
zero hits in logs and traces; the memory alert fires in a drill.

## First tasks

Done: ADR 0010 (Langfuse off the serving box, not before masking), the logger with the field
allowlist and the canary test, the Compose stack.

1. Audit row schema and the hash-chain spec, reviewed by Rajesh and Indra.
2. Alert email: built (`utinix.pulse.alerting`, `make pulse-alert-test`). A human puts the
   relay settings on the Spark; see `deploy/pulse/README.md#alert-email`.
