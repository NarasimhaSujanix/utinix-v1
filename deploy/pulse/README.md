# Pulse: observability for one Spark

Owner: Pulse (Lourdu Raju, Indra). Code: `backend/src/utinix/pulse/`. Stack: this folder.

Pulse answers three questions without ever seeing a user's words: is it up, is it fast, is
the box safe. **No content by construction (I-1):** code can only emit constant event names and
allowlisted fields (`pulse/attributes.py`); the collector applies the same allowlist again plus
Aadhaar, phone and email value filters; a canary test pushes fake PII through every path and
fails if any byte of it is exported.

## Run it

```bash
make pulse-up          # 7 containers, 3.7 GiB of hard caps; only Grafana faces the office LAN
make dev-api           # API with Pulse: metrics 127.0.0.1:19464, traces to the collector
make forge-up && eval "$(deploy/cortex/run-local.sh env)"
make forge-smoke       # model calls through Cortex, reported to Pulse
make pulse-status      # container state + every Prometheus target
make pulse-check       # promtool config/rules/unit tests + collector config validation
make pulse-down        # stop; data volumes are kept
```

Grafana: **http://192.168.0.127:13000** from any office machine (http://localhost:13000 on the
Spark). Viewing needs no login: anonymous visitors are read-only Viewers (no editing, no
Explore). Editors and admins sign in; the admin password is set and kept by the Pulse owner.
Folder **Utinix**: *Answers* (SLOs, incident clock), *Models* (Forge), *Box* (memory floor,
disk, clock, Pulse itself). Click an exemplar dot on a latency chart to open that request's
trace in Tempo; from the trace, "Logs for this span" opens its log lines in Loki.

| Port (127.0.0.1 unless noted) | What |
|---|---|
| 13000 | Grafana (office LAN, read-only without login) |
| 19090 | Prometheus (30 days, 8 GB cap, exemplars on) |
| 19093 | Alertmanager |
| 13100 | Loki (logs, 180 days: CERT-In) |
| 13200 | Tempo (traces, 7 days) |
| 14317 / 14318 | OTel Collector OTLP gRPC / HTTP |
| 19464 / 19465 | `/metrics` of the API / of `forge-smoke` |
| 19467 / 19468 | `/metrics` of the Lens worker / of the scan worker |
| 19466 / 19469 | `/metrics` of the SIEM shipper / of the audit relay |
| 19100 | node-exporter |

## How a signal flows

- **Metrics:** each process serves `/metrics` on a private port (never the public API);
  Prometheus scrapes it, vLLM, node-exporter and the stack itself every 15 s. A process with no
  `UTINIX_METRICS_PORT` is never seen. `utinix lens start` sets 19467; start the scan worker with
  `UTINIX_METRICS_PORT=19468`. One port per process: a second worker on the same machine needs its
  own port and target. A worker in a container listens on the container's own 127.0.0.1, so
  Prometheus does not reach it.
- **Traces:** OTLP to the collector, which re-applies the allowlist and forwards to Tempo.
  FastAPI's built-in telemetry is switched off: it would record raw URLs.
- **Logs:** JSON lines to `$UTINIX_LOG_DIR/<service>.jsonl` (rotated, 50 MB x 5); the collector
  tails them (survives restarts via its checkpoint) into Loki, with `trace_id` attached.

How to log, from any layer:

```python
log = logging.getLogger("utinix.weave")
log.info("weave.answer", extra={"utinix.answer.outcome": "refused"})   # good
log.info(f"answered {question}")   # becomes event "log.redacted", nothing else survives
```

New field? Add it to `ALLOWED_KEYS` and to `otelcol.yaml` `redaction.allowed_keys` (a test
checks they match). It must never hold text, names or numbers that identify a person.

## Alerts and what to do

SLOs (P0): 99.5% of answers succeed; 99% show the first word within 1.5 s. Burn-rate alerts
page at 14.4x budget spend (1 h, confirmed over 5 m) and warn at 6x (6 h, confirmed 30 m).
Alerts show in Grafana and Alertmanager, and go out by email once this machine is set up
for it ([alert-email](#alert-email)). Watchdog never emails.

### answers-failing
`AnswerErrorBudgetBurnFast/Slow`. Models dashboard, "Failed model calls by outcome".
`overloaded`: at the 32-generation cap, expected under peaks. `unavailable`/`timeout`: check
`make pulse-status`, then `deploy/cortex/run-local.sh` logs in `$XDG_RUNTIME_DIR/utinix-forge/`.

### first-word-slow
`FirstTokenSlowBurnFast/Slow`. Compare "First word" (ours) with "Engine time to first token":
same, so the engine is slow (queue, KV cache, long prompts); ours higher, so time is lost
before the model (retrieval, masking). Click an exemplar for the slow trace.

### search-slow
`SearchSlow` (search p95 over 2 s for 15 min). Speed dashboard, "Search p95 by stage": `embed`
or `rerank` high means the embed or rerank server (Models dashboard); `knowledge` high means
Vault's `retrieval.search_chunks` (Postgres load, a missing index); `chat_files` high means a
chat with many large files (lens flow only).

### chat-files-not-read
`ChatFilesNotRead` (lens flow only). The Lens worker claims chat files but gives every one back:
a service the read needs is down (embed server, OCR, a parser sandbox). Check the embed server,
then the Lens worker log for `vault.chat_file.read` with outcome `released`. The files wait and
are read once it is back; nothing is lost. Speed dashboard, "Chat files read by outcome".

### memory
`MemoryFloorWarning` (< 34 GiB) / `MemoryFloorCritical` (< 30 GiB). Box dashboard. Stop what
is not serving first: CI, staging, benchmarks. Never stop another team's service without
its owner. Then `make forge-check` to confirm the budget still holds.

### model-down
`ModelServerDown`. `curl 127.0.0.1:1800X/health`; restart that server with
`deploy/cortex/run-local.sh start <server>`; read its log tail if it exits.

### api-down
`ApiDown`. The API is not answering its metrics port; check the process and its log file.

### queue
`ModelQueueBacklog` / `ModelKvCacheFull`. Sustained load beyond capacity. Do not raise
`max_num_seqs` or the KV size without re-running `make forge-check`.

### clock
`ClockNotSynced` / `ClockOffsetHigh`. CERT-In needs NIC/NPL time. This Spark uses
systemd-timesyncd: apply `timesyncd-utinix.conf` (needs sudo, a human step; commands in the
file), then `timedatectl show-timesync -p ServerName` must name a NIC or NPL server. The alerts
check that the clock is synced, not which server it uses. `chrony-utinix.conf` is the same
setting for machines that run chrony.

### disk
`DiskFillingUp`. Loki keeps 180 days by design; Prometheus is capped at 8 GB. Look for
model weights or Docker images to prune first.

### audit-backup
`AuditBackupTooOld`: no checked copy of the audit log on the second machine for 3 hours.
`AuditBackupNeverCopied`: the timer was installed 3 hours ago and no copy has been checked yet.
`systemctl --user status utinix-audit-backup`, then `deploy/pulse/audit-backup.sh run` by hand:
it says what failed (the second machine, its login, the database container). Set-up is in
[Audit backup](#audit-backup-set-up).

### pulse-down
`TelemetryPipelineDown` / `TelemetryExportFailing`. `make pulse-status`; `docker compose -f
deploy/pulse/compose.yaml logs <service>`. The app keeps working without Pulse; logs wait in
files and the collector catches up from its checkpoint.

### siem
`SiemBehind` / `SiemShipperDown`. The audit trail reaches the customer's SIEM through
`utinix-siem-shipper` (CEF over syslog/TLS, RFC 5425, port 6514). While the SIEM is unreachable
nothing is lost: rows wait in `utinix_audit`, the cursor in `audit.siem_cursor` stays put, and
retention refuses to drop a month that still holds unsent rows. Once the SIEM is back the shipper
catches up from the cursor; the SIEM may see a few lines twice and can drop them by `externalId`
(`<org>:<seq>`).

1. Is it running? `up{job="utinix-siem-shipper"}`; its logs say `audit.siem.unavailable` with
   `error.type` `unreachable` (network, firewall, SIEM down) or `tls` (certificate or name).
2. As an auditor: `SELECT seq, sent_at, failed_at, last_error_code FROM audit.siem_cursor`
   (set `app.org_id` first).
3. `tls`: check `UTINIX_SIEM_CA_FILE` signs the SIEM's certificate and `UTINIX_SIEM_SERVER_NAME`
   matches it; renew the client certificate if the SIEM wants one.

Settings (all from the environment; secrets in files, never in the repo):
`UTINIX_AUDIT_SHIPPER_DATABASE_URL` (a login in `utinix_audit_shipper`), `UTINIX_SIEM_HOST`,
`UTINIX_SIEM_PORT` (6514), `UTINIX_SIEM_CA_FILE`, optional `UTINIX_SIEM_SERVER_NAME`,
`UTINIX_SIEM_CERT_FILE` + `UTINIX_SIEM_KEY_FILE`, `UTINIX_SIEM_HOSTNAME`, and
`UTINIX_METRICS_PORT=19466` so Prometheus can scrape it. There is no plaintext mode.

### audit-relay
`AuditDecisionsWaiting` / `AuditRelayDown`. An admin decision (a held document accepted, a
collection created, feedback closed, a policy change applied) first writes its audit row to
`ops.outbox`. `utinix-audit-relay` copies those rows into `utinix_audit`, from where the SIEM
shipper sends them on. Nothing is lost while it is down; the rows wait.

1. Is it running? `up{job="utinix-audit-relay"}`; `audit.relay.unavailable` in its logs means one
   of the two databases is down.
2. A row it cannot record is tried again, at most an hour apart, and never dropped. As the
   migrator: `SELECT id, topic, attempts, last_error_code FROM ops.outbox WHERE sent_at IS NULL`.

A crash can record one decision twice; both rows carry the same `outbox_id`. Settings:
`UTINIX_WORKER_DATABASE_URL`, `UTINIX_AUDIT_DATABASE_URL` (a login in `utinix_audit_writer`),
`UTINIX_HMAC_KEY_FILE` (the API's own key file, so a person has one hash everywhere) and
`UTINIX_METRICS_PORT=19469`.

### Watchdog
Always firing by design. If it is missing from Alertmanager, alerting itself is broken.

### alerts-page
The admin portal's **Monitoring & audit > Alerts** shows the same alerts when the API runs with
`UTINIX_ALERTS=1`. *Acknowledge* is an Alertmanager silence for that one alert, for four hours; if
it still fires then, it is open again. Who did it is in the audit log (`alert.acknowledged`). To
undo one early: Alertmanager > Silences > Expire. Rules are changed here, in
`prometheus/rules/utinix.yml`, by pull request.

### alert-email
Every alert except Watchdog is emailed through the utility's SMTP relay, firing and resolved,
grouped by alert name. Emails carry the alert name, severity, summary, a runbook link and the
Grafana link: names and numbers only, never user content (I-1).

Set up once per machine by a human (the settings and password never go in the repo):

```bash
mkdir -p ~/.config/utinix && chmod 700 ~/.config/utinix
cat > ~/.config/utinix/alerting.env <<'END'
UTINIX_SMTP_SMARTHOST=<relay host>:587
UTINIX_SMTP_FROM=<sender address the relay allows>
UTINIX_ALERT_EMAIL_TO=<on-call address>, <second address>
UTINIX_SMTP_USERNAME=<login, or delete this line if the relay needs none>
END
# Only if the relay needs a login: type the password, then Ctrl-D (it is not echoed).
(umask 077; read -rs p; printf '%s\n' "$p" > ~/.config/utinix/smtp-password)
make pulse-up          # prints "alerts: email to N recipient(s) via ..."
make pulse-alert-test  # a test email arrives within about a minute
```

`make pulse-up` renders the config Alertmanager runs (`utinix.pulse.alerting`) into
`$UTINIX_STATE_DIR/alertmanager-config`; with no settings file it is the repo copy and nothing
leaves the box. Alertmanager reads the password file itself, mounted read-only; the rendered
config holds only its path. The relay must use STARTTLS (set `UTINIX_SMTP_REQUIRE_TLS=false`
only for a relay on this machine). Wrong settings stop `make pulse-up` with the reason.
No email arriving: `docker logs utinix-pulse-alertmanager-1 | grep -i notify`.

## Audit backup set-up

`audit-backup.sh run` copies the whole `utinix_audit` database to a second machine every hour,
encrypted, and checks the copy there. At most the last hour of audit rows can be lost with this
machine. Copies must stay in India (I-11). It covers the audit database only.

1. **Key holder, not on this machine:** make the key pair, and keep `audit-backup.key` in two
   safe places. Without it no copy can be read; with it, anyone can read them all.
   ```bash
   openssl req -x509 -newkey rsa:3072 -days 3650 -subj /CN=utinix-audit-backup \
     -keyout audit-backup.key -out audit-backup.crt
   ```
2. **Second machine:** a login and a folder for the copies, and a daily job there that removes
   old ones (`find <folder> -mindepth 1 -maxdepth 1 -name 'utinix-audit-*' -mtime +35 -exec rm -r {} +`).
   Each copy holds all the rows, so 35 days of copies is enough. This machine never deletes one.
3. **This machine:** connect once with `ssh` so its host key is known, then, from the checkout
   and with the same `UTINIX_STATE_DIR` as `make pulse-up` (if you changed it):
   ```bash
   cat > ~/.config/utinix/audit-backup.env <<'END'
   UTINIX_AUDIT_BACKUP_TARGET=<user>@<second machine>:<absolute folder>
   UTINIX_AUDIT_BACKUP_CERT=<absolute path of audit-backup.crt>
   END
   deploy/pulse/audit-backup.sh run
   make pulse-audit-backup               # installs the unit for this checkout and starts the timer
   sudo loginctl enable-linger "$USER"   # so it also runs while nobody is signed in
   ```
   The unit in `deploy/pulse/systemd/` is a template: `make pulse-audit-backup` writes it with
   this checkout's path and the state folder node-exporter reads. Run it again after moving the
   checkout. From then on `AuditBackupNeverCopied` warns if no copy is checked within 3 hours.

**Restore drill** (every quarter, by someone who did not set it up): copy one folder back and run
`audit-backup.sh restore utinix-audit-<time>.cms audit-backup.key audit_drill`. It restores into a
new database, never over the live one, and checks every chain against the heads recorded at backup
time. On another server, create the roles first (`alembic -c migrations/audit/alembic.ini upgrade
head` on an empty database). Record the time it took, then `DROP DATABASE audit_drill`.

## CERT-In (I-11)

- Logs: 180 days on local disk (in India by definition), `loki.yaml` `retention_period`.
- Audit trail to the SIEM: `utinix-siem-shipper`, syslog over TLS in CEF (see [siem](#siem)).
- Clock: NIC/NPL via systemd-timesyncd (`timesyncd-utinix.conf`), alerts on drift. Not yet
  applied on Spark A: it still syncs to ntp.ubuntu.com.
- 6-hour reporting: the Answers dashboard's incident clock shows hours since the oldest
  critical alert began. Whether an incident is reportable is a human decision.

## Office access, and what it exposes

`make pulse-up` binds Grafana to all interfaces (`UTINIX_GRAFANA_ADDR=0.0.0.0`); running
`docker compose` directly keeps it on 127.0.0.1. The host firewall (ufw) decides who reaches it.
Open it to the office subnet only (a human with sudo):

```bash
sudo ufw allow from 192.168.0.0/24 to any port 13000 proto tcp comment 'Grafana read-only'
```

A Viewer can run any read query through Grafana's API, not just the dashboards. That is
acceptable only because no user content exists in Pulse (I-1, the canary test). If content ever
needs to be stored, turn anonymous access off first (`GF_AUTH_ANONYMOUS_ENABLED`).

## Not yet (P1)

Langfuse (needs content masking first), an outbound alert channel, tail-based trace sampling
(today every trace is kept; volume on one box is small), GPU metrics (dcgm-exporter does not
support GB10 unified memory; vLLM's own metrics cover the models).
