# My work, end to end: Lourdu Raju

**Utinix v1 · Work playbook · version 2.0 · 15 Dec 2026**

Roles: **Cortex + Forge** (owner), **Pulse** (owner with Indra), **Bedrock** (owner, deferred this
phase), **project lead** for repo rules and the phase plan. This replaces the earlier P0 playbook,
which still described TEI, k3s and two Sparks.

Every link below is on the public GitHub repo or the office Grafana, so anyone in the office can
open it.

## At a glance

| | |
|---|---|
| **Where** | One machine, Spark A, 192.168.0.127 (121.7 GiB unified memory). Spark B not in use yet ([ADR 0003](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0003-local-processes-before-k3s.md)). |
| **Models** | vLLM 0.33 serves reason (Qwen3.6-35B-A3B NVFP4), embed (bge-m3) and rerank (Qwen3-Reranker-0.6B) on 127.0.0.1:18000-18002 ([ADR 0004](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0004-reason-model-and-memory-budget.md), [ADR 0016](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0016-vllm-for-all-servers.md)). |
| **Speed today** | First word ~78 ms · 84 tok/s for one user · 32 answers at once all OK · embed 9 ms · rerank 20 passages 23 ms. |
| **Memory** | Models use ~36 GiB, Pulse ~0.6 GiB; 60 GiB free. Floor 30 GiB, warning 34 GiB, checked by `make forge-check` and alerted by Pulse. |
| **Monitoring** | Grafana for the office: **http://192.168.0.127:13000** (view without login). |
| **Status** | Stages 0-4 done. Stage 5 needs three actions from me. Stages 6-11 are next. |

## Who waits on me

| Person | Layer | Waits on me for | Status |
|---|---|---|---|
| Madhan | Weave | `reason`, `draft`, `swift` through Cortex; first-word speed; prompt layout for the prefix cache | Ready to use |
| Narashimha | Lens | `embed` (dense vectors) and `rerank` | Ready to use |
| Dasharatha | Conduit | Model aliases, typed failures (`ModelOverloaded`, `ModelTimeout`) for queueing and 429s | Ready to use |
| Kartick | Shield + Proof | Memory reserved for guard models (0.095); Proof runs against the real models | Reservation in place; guards not served yet |
| Indra | Vault, Pulse | Pulse co-owner; audit-log design; logs kept 180 days | Pulse live |
| Rajesh | Keystone | Bedrock for Keycloak when k3s arrives | Deferred (ADR 0003) |
| Everyone | All layers | CI that can pass; rules in the repo that match reality | CI moved to GitHub arm64 runners |

## Stage 0 · Foundation: repo, rules, teams · DONE

- **Who:** me as project lead, with the leads team.
- **What I did:**
  - Monorepo with module walls ([ADR 0001](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0001-monorepo-and-module-walls.md)) and the licence policy ([ADR 0002](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0002-licence-policy.md)).
  - A team per layer and CODEOWNERS; branch rules on main.
  - 13 onboarding guides, merged on 15 Dec.
- **Done when:** every layer owner has a guide, a team and a place to work. **Proof:** [README](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/README.md), [GUIDE](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/GUIDE.md), [AGENTS.md](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/AGENTS.md).

## Stage 1 · Forge: models served on the Spark · DONE

- **Who:** me. Model choice agreed with Madhan and Kartick.
- **What I did:**
  - Pinned weights by commit hash.
  - Wrote one catalogue ([catalogue.yaml](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/cortex/catalogue.yaml)) that both the start script and the budget check read.
  - Fixed three problems found under load:
    - vLLM mis-measured unified memory, so the reason server took 46 GiB instead of 31; fixed by pinning the KV cache size.
    - Draft JSON was padded with thousands of spaces; fixed in xgrammar.
    - The reranker had no KV cache; given its own share of memory.
- **Done when:** `make forge-up` starts all three servers, `make forge-check` holds the budget, and `make forge-smoke` passes. **Proof:** 32/32 concurrent answers, 20/20 drafts valid.

## Stage 2 · Cortex: one client for every model call · DONE

- **Who:** me. Used by Madhan (Weave), Narashimha (Lens) and Dasharatha (Conduit).
- **What I did:**
  - Ports and fakes, so other layers build without a GPU.
  - Streaming with two deadlines: first word, and whole answer.
  - Typed failures. Generation is never retried.
  - Hidden reasoning is dropped.
  - Every call recorded as numbers only.
- **Done when:** other layers call `reason`, `draft`, `swift`, `embed` and `rerank` through Cortex and never name a model. **Proof:** 62 Cortex unit tests, and the [Cortex guide](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/backend/src/utinix/cortex/README.md).

## Stage 3 · Pulse: see everything, store no content · DONE

- **Who:** me with Indra.
- **What I did:**
  - Code that can only export constant event names and allowlisted fields (I-1).
  - A second allowlist in the collector.
  - A canary test that pushes fake Aadhaar, phone, email and consumer numbers through every path.
  - Prometheus, Loki (180 days, CERT-In), Tempo, Grafana and Alertmanager, all capped at 3.7 GiB.
  - Burn-rate SLO alerts, memory alarms, a Watchdog alert, and a CERT-In incident clock.
- **Done when:** a slow request can be followed from its chart dot to its trace and its logs, with no user text anywhere. **Proof:** the [Pulse runbook](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/pulse/README.md), the canary test, a drill alert that fired end to end, and [ADR 0017](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0017-pulse-stack-versions.md).

## Stage 4 · Audit and fix · DONE (15 Dec)

- **Who:** me, with five AI agents: three reviewers and two researchers. Every finding was reproduced before it was fixed.
- **What was found and fixed:**
  - **Cortex:**
    - A cut-off or aborted stream counted as a good answer.
    - Cancellations were recorded as errors.
    - A caller could spend the whole token budget on hidden thinking and get an empty answer.
    - Malformed model replies raised untyped errors.
    - Rerank passages could inject template tokens.
    - The start/stop script could hang, hide catalogue errors, or kill the wrong process.
  - **Pulse:**
    - Two paths could leak content: a forged log field, and the client's `tracestate` header.
    - An alert would have paged every idle night.
    - "No errors" showed as "no data".
    - One alert used metric names that don't exist, so it could never fire.
    - Losing node-exporter silenced the memory alarms.
    - Rotated log files were skipped.
    - "Logs for this span" found nothing.
  - **Docs:** about 40 stale statements (TEI, k3s, Spark B, wrong folders, wrong aliases) fixed across 16 files.
  - **ADRs** 0003, 0004, 0010, 0016 and 0017 written.
- **Done when:** every finding has a fix and a regression test. **Proof:** 114 backend tests and 10 alert tests pass; commit `fix(repo): resolve review findings…`.

## Stage 5 · Open to the office · MY ACTIONS NEEDED

- **Who:** me (these need sudo or a decision, so no agent does them).
- **What I do:** the three steps below.

**Step 1. Open Grafana to the office LAN only:**

```bash
sudo ufw allow from 192.168.0.0/24 to any port 13000 proto tcp comment 'Grafana read-only'
```

**Step 2. Sync the clock to NIC/NPL** (CERT-In; today it syncs to ntp.ubuntu.com). Use the
commands in [timesyncd-utinix.conf](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/pulse/timesyncd-utinix.conf),
then check that `timedatectl show-timesync -p ServerName` names a NIC or NPL server.

**Step 3. Turn on alert email.** Chosen: email through the utility's SMTP relay (Telegram
would send alert names to a foreign cloud; SMS needs a DLT-registered gateway). The code is
built and tested; I get the relay host, sender address and recipients from IT, put them in
`~/.config/utinix/alerting.env` (and the password, if any, in its own file) as the
[Pulse runbook](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/pulse/README.md#alert-email)
shows, then run `make pulse-up` and `make pulse-alert-test`.

- **Done when:** a colleague's laptop opens the dashboards, ServerName is a NIC or NPL server, and a test alert reaches a person.

## Stage 6 · Make it survive · NEXT (1 day)

- **Who:** me.
- **What I do:**
  - **systemd units** for the three vLLM servers: `Restart=on-failure`, `TimeoutStartSec=600`, `TimeoutStopSec` longer than the 60 s drain, and a warm-up request after `/health` passes.
  - **API readiness:** make `/healthz` report whether the models are ready, using `Cortex.ready()`.
  - **Offline kernels:** download FlashInfer kernels into the vLLM environment (`vllm download-kernels`) so start-up never needs the internet.
  - **Memory hygiene** (needs sudo): `vm.swappiness=1`, and `drop_caches` before loading models. Do not use `--load-format fastsafetensors`, which has been reported to freeze GB10 machines.
  - **Backups:** back up Loki to a second disk; today one disk failure loses 180 days of logs.
- **Done when:** a reboot brings everything back with no human, and a server restart under load drops no answers.

## Stage 7 · Make it faster · NEXT (research-backed)

- **Who:** me. The prompt-layout step needs Madhan; priorities need Dasharatha.
- **What I do,** in order of value for effort:
  1. **MTP speculative decoding:** `--speculative-config '{"method":"mtp","num_speculative_tokens":2}'`. Reported on this exact model on GB10: +45% decode for one user, +29% at 32 users. KV capacity drops about 20%. Not yet tested with JSON drafts. A/B test at 1, 8 and 32 users, and check outputs match at temperature 0.
  2. **Prefix cache:** it hits 0% today. This model caches in blocks of 1,088 tokens, so the fixed part of every prompt must come first, stay byte-identical and be longer than 1,088 tokens, with passages and the question after it. This is Weave's prompt, so Madhan owns the change and I measure it.
  3. **Priority scheduling:** `--scheduling-policy priority`, with cited answers placed ahead of drafts.
  4. **Try `--performance-mode interactivity`;** keep it only if 32 users don't get slower.
  5. **Leave these alone:** native FP4 kernels (Marlin is still as fast or faster on GB10, and the alternatives crash) and FP8 KV cache (the cache is only 16% used, and FP8 could change quoted text).
- **Done when:** first-word p95 stays under 1.5 s while drafts run, and each change has a before and after number in Grafana.

## Stage 8 · Measure answer quality without storing content · NEXT

- **Who:** me with Madhan (metrics in Weave) and Kartick (Proof).
- **What I do:**
  - **Weave counters:** grounded / refused (by type) / error; quote-verifier pass and fail (I-4); citations per answer; empty-retrieval rate; top-1 similarity; thumbs up and down. All are numbers, never text.
  - **Canary prober:** asks a fixed, non-personal policy question every 10 minutes and checks the citation and the first-word time. Its traffic is kept out of the SLO.
  - **Log-based alerts in Loki:** any `log.redacted` event (an early I-1 warning), spikes in denied permissions (I-5), and approver equal to requester (I-8/I-9).
  - **GenAI semantic conventions:** adopt the OpenTelemetry `gen_ai.*` names on spans, but never the message attributes. They are still marked Development, so keep our own metric names and map them.
  - **Langfuse** waits for P1 on Spark B, after masking ([ADR 0010](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0010-langfuse-off-the-serving-box.md)).
- **Done when:** a drop in grounded answers or a rise in refusals pages someone within an hour, with no prompt text stored.

## Stage 9 · Compliance evidence · NEXT

- **Who:** me with Indra (audit log) and the CISO (decisions).

| Obligation | Source | Today | Gap and my action |
|---|---|---|---|
| Clocks synced to NIC/NPL | CERT-In directions, 28 Apr 2022 (i) | Drift alerts exist | Apply timesyncd (Stage 5) |
| Report incidents within 6 h | CERT-In (ii) | Incident clock on the Answers dashboard | Alert channel, and an incident runbook with the CERT-In template |
| Logs of all ICT systems, 180 days, in India | CERT-In (iv) | App logs, 180 days, on this box | Add OS, SSH, sudo, Docker and firewall logs; back up Loki |
| Security logs kept for 1 year | DPDP Rules 2025, Rule 6 (from 13 May 2027; plan 03 makes it P1) | 180 days | Raise audit and security streams to 365 days before P1 |
| Breach report within 72 h | DPDP Rule 7 | None | Alerts on bulk or anomalous access, and a breach runbook |
| Report to CSIRT-Power; annual VAPT | CEA cyber security regulations 2026 (from 1 Apr 2027) | None | CISO to confirm scope; add a reporting route |
| Tamper-evident audit trail | I-8, I-9, audit | Logs only | Hash-chain audit rows, sign the head every hour, copy to a second machine (with Indra) |

## Stage 10 · Bedrock when Spark B arrives · LATER

- **Who:** me, with Rajesh (Keycloak) and Indra (Postgres).
- **What I do:**
  - k3s, a signed bundle, Flux, and a CI runner on Spark B (never on Spark A).
  - Render the model manifests with `make forge-render`; they are already tested.
  - Move Pulse and Langfuse off the serving box.
- **Trigger:** before the P0 pilot opens to testers, or when a second service needs isolation ([ADR 0003](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/0003-local-processes-before-k3s.md)).

## Stage 11 · Pilot gate and sign-off · LATER

- **Who:** me as lead, with Kartick (Proof gate) and every owner.
- **What I do:**
  - Run the gate on recorded and live answers.
  - Freeze model digests.
  - Write the capacity note for P1.
- **Lead rhythm:**
  - Daily 15-minute check-in on blockers.
  - Weekly PR list, scoped to P0 feature IDs only.
  - The gate ships, not the calendar.
- **Done when:** Proof passes (P0: 80% correct, 10% false), the SLOs hold for a week, and the compliance gaps marked P0 are closed.

## Commands

Everything below is also one command, `cli/utinix` (`up`, `down`, `status`, `test`, `ask`,
`models …`, `pulse …`, `api …`, `logs`), and one page on the Spark: `cli/utinix console start`,
then http://127.0.0.1:13080 for every port, model checks and a box to ask the model
([cli/README.md](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/cli/README.md)).

```bash
make forge-up          # start reason, embed, rerank (one at a time, waits for health)
make forge-status      # pids, health, free memory
make forge-smoke       # every alias + latency numbers (reports to Pulse)
make forge-down        # stop and wait until memory is free
make forge-check       # catalogue + memory budget (CI runs this)
make pulse-up          # monitoring stack; Grafana for the office on :13000
make pulse-status      # every scrape target
make pulse-check       # alert rules unit-tested + collector config valid
make dev-api           # API on :8000 with metrics, traces and logs
make ci                # everything CI runs, locally first
```

## Links (all public)

| What | Link |
|---|---|
| Repository | https://github.com/SujanixPvtLtd/utinix-v1 |
| This playbook (Markdown / PDF) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/lourdu-raju-e2e-playbook.md · [PDF](https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/playbook/lourdu-raju-e2e-playbook.pdf) |
| Grafana (office LAN) | http://192.168.0.127:13000 |
| Console (on the Spark) | http://127.0.0.1:13080 |
| Forge runbook | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/cortex/README.md |
| Pulse runbook and alert actions | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/pulse/README.md |
| Model catalogue | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/cortex/catalogue.yaml |
| Alert rules | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/deploy/pulse/prometheus/rules/utinix.yml |
| Decisions (ADRs) | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/adr/README.md |
| Team guide | https://github.com/SujanixPvtLtd/utinix-v1/blob/main/docs/GUIDE.md |

## Research sources (15 Dec 2026)

- MTP on Qwen3.6-35B-A3B NVFP4, DGX Spark: [NVIDIA forum benchmark](https://forums.developer.nvidia.com/t/benchmark-report-qwen3-6-35b-a3b-nvfp4-on-nvidia-dgx-spark-jetson-thor-blackwell-6000-pro/371810) · [vLLM Qwen3.5/3.6 recipe](https://docs.vllm.ai/projects/recipes/en/stable/Qwen/Qwen3.5.html)
- Prefix cache on hybrid models: [vLLM issue #40696](https://github.com/vllm-project/vllm/issues/40696)
- Native FP4 on GB10: [NVIDIA forum](https://forums.developer.nvidia.com/t/state-of-native-nvfp4-kernel-support-on-gb10/372559)
- GB10 memory: [memory creep on DGX Spark](https://forums.developer.nvidia.com/t/memory-creep-on-dgx-spark-where-your-128-gb-actually-goes-and-how-to-stop-it/364886) · [DGX Spark known issues](https://docs.nvidia.com/dgx/dgx-spark/known-issues.html)
- Alertmanager receivers: [Prometheus docs](https://prometheus.io/docs/alerting/latest/configuration/) · Grafana OnCall OSS archived: [Grafana blog](https://grafana.com/blog/grafana-oncall-maintenance-mode/)
- GenAI semantic conventions: [metrics](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-metrics.md)
- CERT-In directions: [official PDF](https://www.cert-in.org.in/PDF/CERT-In_Directions_70B_28.04.2022.pdf) · DPDP Rules: [summary](https://www.india-briefing.com/news/dpdp-rules-2025-india-data-protection-law-compliance-40769.html/) (verify on eGazette) · CEA 2026: [summary](https://www.insightsonindia.com/2026/08/17/central-electricity-authority-cyber-security-in-power-sector-regulations-2026/)

Uncertain points, marked so nobody treats them as settled:
- MTP has not been tested with xgrammar JSON drafts.
- The DPDP and CEA terms come from secondary sources; verify them on eGazette.
- `/health` behaviour during a drain is unconfirmed.
