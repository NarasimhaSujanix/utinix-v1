# 0017. Pulse stack: Tempo 2.10 and the local Compose stack

- Status: Accepted
- Date: 2026-12-15
- Owner: Pulse (Lourdu Raju, Indra)
- Reviewers: leads, bedrock

## Context

Plan 03 lists Tempo 3.1.2. Tempo 3.x requires a Kafka-compatible queue between distributor and
ingesters, which is a heavy extra service for one box with a 4 GiB observability budget.

## Decision

Pulse runs Tempo 2.10.11 (single binary, local storage, 7-day retention) next to OTel Collector
0.167, Prometheus 3.17, Alertmanager 0.35, Loki 3.7 (180 days), Grafana 13.3 and node-exporter,
all pinned by digest in `deploy/pulse/compose.yaml`, with hard memory caps totalling 3.7 GiB.
Only Grafana listens on the office network (read-only viewers without login); the rest bind to
127.0.0.1.

## Alternatives considered

| Option | Why not |
|---|---|
| Tempo 3.1.2 + Kafka/Redpanda | Extra stateful service and memory for no gain at this volume |
| No tracing | Loses the exemplar to trace to logs path that makes slow requests debuggable |

## Switch trigger

Moving Pulse to k3s or to multiple nodes, or trace volume beyond one node.

## Consequences

Upgrading to Tempo 3 later needs a queue and a storage migration; trace retention is short (7 days)
by design. DPDP Rules require security logs for at least one year from P1 (plan 03 section 2):
raise Loki retention for audit and security streams before then.
