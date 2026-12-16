# 0015. Sujanix fleet console (super-admin portal for Sujanix staff)

- Status: Proposed (new scope: needs leads' approval and a phase slot)
- Date: 2026-12-15
- Owner: Pulse (Lourdu Raju, Indra), with Bedrock
- Reviewers: leads, Keystone (Rajesh), Shield + Proof (Kartick), Converse Admin

## Context

Plan 03 builds two apps per customer: the staff chat app and the customer's admin console
(prototype: 11 sections, from "Users & access" to "Deployment"). Both run inside the customer's
network. Once several utilities run Utinix, Sujanix support and operations staff need one place
to see every deployment's health, version, licence and open incidents, to plan updates, and to
meet support SLAs.

The constraints come from the plan and from the customers:

- On-prem and air-gapped installs (P4). Sujanix has **no inbound access** to a customer network.
- I-1 and DPDP: no user text, names, emails, documents or answers may leave the customer.
- The customer must be able to see exactly what is sent and switch it off.
- CERT-In: the customer reports incidents within 6 hours; Sujanix must help, not slow it down.

## Decision

Build a separate **fleet console** that Sujanix runs in its own environment. Customer
deployments report to it through a **beacon** that sends only allowlisted, content-free health
data. The console never connects into a customer network.

### 1. What a deployment sends (the beacon report)

One signed JSON report every 5 minutes, defined by `contracts/fleet/beacon-report.schema.json`
(versioned, `additionalProperties: false` at every level):

| Group | Fields (examples) |
|---|---|
| Identity | deployment id, customer id, edition, bundle version and digest, report time |
| Platform | node count and status, k3s version, CPU/RAM/disk %, `MemAvailable`, GPU memory and temperature |
| Services | up/down and restart count per component (api, worker, vLLM, Postgres, SeaweedFS, Keycloak) |
| Quality | TTFT p50/p95, error rate, refusal rate by type, Proof gate result of the running release |
| Operations | last successful backup and restore drill, certificate expiry, NTP drift, disk forecast |
| Usage (counts only) | active users 1/7/30 days, seats licensed vs used, requests per day, tokens per day |
| Security | image CVE counts by severity, failed sign-ins count, open incident count and severity |

Never sent: user text, names, emails, groups, document titles, prompts, answers, IP addresses,
audit rows. A CI test feeds a seeded canary string through Pulse and fails if it appears in a
beacon report (the same canary scan as I-1).

### 2. How it travels (three modes, chosen by the customer)

| Mode | How | For |
|---|---|---|
| Connected | Outbound HTTPS push, mTLS client certificate per deployment, through the customer's egress proxy | Sovereign cloud, connected on-prem |
| Restricted | Same, but held for review: the customer admin approves each daily batch | Sites that want a human in the loop |
| Air-gapped | Admin console exports a signed, encrypted **support bundle** file; carried and uploaded by hand | P4 air-gapped sites |

The customer's admin console gets a page, **Deployment > Support & telemetry**, showing the last
report exactly as sent, the mode, and an off switch. Remote access for support is a separate,
customer-initiated, time-boxed session (P3+), never a standing tunnel.

### 3. What Sujanix staff can do in the console

| Area | Pages |
|---|---|
| Fleet overview | All deployments with health (green/amber/red), version, last report, open alerts |
| Deployment detail | Platform, services, quality, operations and security panels from the reports; trend charts |
| Releases | Bundle versions per deployment, rollout rings (staging -> pilot -> all), advisories affecting a version |
| Alerts and incidents | Rules over reports (missed reports, memory, backup age, cert expiry, gate failure); incident timeline with the CERT-In 6 h clock |
| Licences | Customer, edition, seats, expiry; issues signed licence files (offline-verifiable) |
| Support | Tickets linked to deployments, uploaded support bundles, SLA timers |
| Staff and audit | Which staff can see which customers; every staff view and action audited |

### 4. Architecture

- **Deployables:** `fleet-api` (FastAPI) and `fleet-web` (React, same design system), in this
  monorepo under `fleet/` as a **separate package** `utinix_fleet`. It must not import `utinix`
  (import-linter contract), and `utinix` must not import it. The only shared thing is the
  beacon contract in `contracts/fleet/`.
- **Identity:** a separate Keycloak realm `sujanix-staff`, WebAuthn (hardware key) required, roles
  `fleet-viewer`, `fleet-operator`, `fleet-licensing`, `fleet-admin`; staff are assigned to
  customers (least privilege). Break-glass access to all customers is logged and alerts the
  fleet admins.
- **Database:** its own Postgres (`fleet`), never on a customer cluster:

  | Schema | Tables |
  |---|---|
  | `customer` | customer, contract, contact (business contacts only) |
  | `fleet` | deployment, node, component_version, release, rollout_ring, deployment_release |
  | `telemetry` | beacon_report (partitioned by day, raw JSON, 400-day retention), health_rollup_hourly |
  | `alerting` | alert_rule, alert, incident, incident_event |
  | `licensing` | entitlement, licence_file (signed), seat_snapshot |
  | `support` | ticket, support_bundle (metadata; files in object storage), sla_timer |
  | `staff` | staff_user (mirror of the realm), customer_assignment |
  | `audit` | staff_action (hash-chained, INSERT-only) |

- **Ingest:** reports are verified (mTLS identity + signature + schema) before they are stored;
  a report that fails validation is rejected whole, never partly stored.
- **Hosting:** an Indian region (sovereign cloud provider or Sujanix's own racks), never on a
  customer's Spark.

### 5. Phasing

| Phase | Scope |
|---|---|
| P0-P1 | Beacon contract and the customer-side "Support & telemetry" page (shows the report locally; nothing is sent) |
| P2 (GA) | Fleet console v1: ingest, fleet overview, deployment detail, alerts, licences; air-gapped bundle upload |
| P3 | Releases and rollout rings, customer-initiated remote support session, incident timeline |
| P4-P5 | Air-gap parity checks; multi-region fleet for the sovereign cloud |

## Alternatives considered

| Option | Why not |
|---|---|
| Add a "super admin" role to each customer's admin console | Sujanix staff would need accounts inside every customer's identity system and network; no fleet view |
| Prometheus remote-write / Grafana Cloud from every site | Sends raw metric labels that can carry names and paths; needs a standing connection; not possible air-gapped |
| VPN or reverse tunnel into customer sites | Customers and CERT-In reviews will refuse standing inbound access; large blast radius |
| Buy a fleet tool (e.g. Rancher Fleet, Datadog) | Covers Kubernetes state, not licences, Proof gates or support bundles; sends data to a third party |

## Switch trigger

- More than 50 deployments, or reports above 1 GB/day: move `telemetry` to a time-series store.
- A customer contract forbids even content-free telemetry: that site runs air-gapped mode only.

## Consequences

- Easier: one view of fleet health; licences and releases tracked per customer; support works
  without touching customer data.
- Harder: a new product surface to build, secure and audit; the beacon contract becomes a
  versioned interface that every release must honour.
- Must verify: canary scan on beacon output; schema rejects unknown fields; the customer off
  switch stops sending within one interval; staff can only see assigned customers.
