# 0003. Local processes before k3s on Spark A

- Status: Accepted (for this phase; revisit before pilot)
- Date: 2026-12-15
- Owner: Bedrock (Lourdu Raju)
- Reviewers: leads, cortex-forge, pulse

## Context

Plan 03 section 3 makes k3s `--cluster-init` on Spark A, with Flux, cosign, Kyverno and a signed
bundle, the P0 platform (WS7, days 1-4). On 2026-12-15 the team chose to get working model serving
and observability first, on one machine, within a day. Building, signing and shipping images and a
cluster would have taken most of the phase before a single answer was served.

## Decision

For now everything runs as local processes on Spark A (192.168.0.127): the three vLLM servers via
`deploy/cortex/run-local.sh` on 127.0.0.1:18000-18002, the API via `make dev-api`, and the Pulse
stack via Docker Compose (`make pulse-up`). The k3s manifests that `make forge-render` produces stay
in the code and stay tested, so the move to k3s needs no redesign; they are not deployed.

## Alternatives considered

| Option | Why not |
|---|---|
| k3s now, as planned | Days of platform work before the first model answer; nothing to deploy yet |
| Docker Compose for the models too | Adds image builds now and is thrown away when k3s arrives |

## Switch trigger

Before the P0 pilot opens to testers, or as soon as a second service needs isolation, restarts or
network policy that local processes cannot give. The pilot is not run on local processes.

## Consequences

- No supervision: a crashed vLLM server stays down until restarted (Pulse alerts `ModelServerDown`).
  systemd units are the next step if k3s is later than a week.
- AGENTS.md says Spark A is production-only and never runs experiments. Until Spark B is in use,
  benchmarks (`make forge-smoke`) and development also run here; keep them short and stop them
  first when `MemoryFloorWarning` fires.
- No signed bundle, Kyverno or NetworkPolicies yet: everything binds to 127.0.0.1 instead, except
  Grafana (read-only on the office network, see `deploy/pulse/README.md`).
