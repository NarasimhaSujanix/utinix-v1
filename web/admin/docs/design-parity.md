# Admin console: design parity with the mockup

The reference design is MD sir's static admin mockup (Amplify app `d35r2uagwjy2fe`, served at
<https://utinix-admin.d35r2uagwjy2fe.amplifyapp.com>). Our console's demo build is served from the
same app's `utinix-admin-live` branch (<https://utinix-admin-live.d35r2uagwjy2fe.amplifyapp.com>). Its look is defined by `css/app.css` and
`css/admin.css`; its screens by `js/acore.js` (shell, router) and `js/p1.js` to `js/p11.js`.
That deployment is the reference only: it is not changed or redeployed from this repo.

This file records how the React console (`web/admin`) differs from it, what was done about it,
and which backend each screen needs. Update it in every PR that changes either.

## Where things stood (2026-12-18, main at 3e9dcca)

- **Screens:** every route of the mockup (133, including detail tabs) has a React page.
- **Look:** palette and layout already followed the mockup. The gaps were in shapes and sizes:
  cards were outlined instead of filled, buttons were pills, the top bar had no breadcrumb and a
  plain search field, rail and logo shapes were circles, charts were grey.
- **Backend:** about 428 endpoints are declared in `src/api/endpoints`. With mocks off, only
  Add documents and Quarantine run on the real API; PR 202 adds seven reads (collections,
  documents, groups, request log, decision log, audit log, health).

## Deliberate differences

| Mockup | Console | Why |
|---|---|---|
| DM Sans from Google Fonts | DM Sans, self-hosted (`@utinix/design` fonts.css), then Noto for the nine Indian scripts | DNR-103: no Google Fonts; the app serves its own font files |
| Hard-coded person "Arjun Kumar", environment menu, "Sovereign mode" chip | Shown only on mocks | I-2 and issue 54: identity comes from the session; the rest waits for Keystone and Pulse |
| Panel shortcuts with counts (approvals, alerts, requests) | Shown on the Overview panel; counts come from the integrations and monitoring endpoints, so they show on mocks only until those are real | Same flow; the endpoints are not P0 |
| Every screen works | Only screens on real endpoints show with mocks off | Repo rule "hidden, not mocked" (`src/config/capabilities.ts`) |

## Visual changes (PR: match the mockup's styles, AD-SH-02)

All in shared code, so every page picks them up:

| Where | Change | Mockup rule |
|---|---|---|
| `src/theme.ts` | Cards filled `bg2`, radius 14, padding 18; `variant="outlined"` is the white bordered card | `.card`, `.card.o` |
| `src/theme.ts` | Buttons radius 8, height 38 (32 small), outlined on the page colour | `.btn`, `.btn.sm`, `.btn.p` |
| `src/theme.ts` | Chips fully round; table cells 11 x 14 px, header 13 px on `bg2`; body 15 px; h1 30 px | `.bdg`, `.tbl`, `.phead h1` |
| `src/theme.ts` | Side-panel items radius 10, selected in `pri-l` / `pri-t` | `.pi`, `.pi.on` |
| `src/layout/AppShell.tsx` | Rail buttons and logo radius 12, selected in `pri-l`; panel 272 px | `.rl`, `.logo`, `.panel` |
| `src/layout/AppShell.tsx` | Top bar 72 px with a breadcrumb, a round grey search with Ctrl K, round icon buttons, coloured environment and sovereign chips (mocks only) | `.topbar`, `.search`, `.circ`, `.env` |
| `src/layout/AppShell.tsx` | Content max 1280 px, padding 32 x 40; health card at the panel foot | `.page`, `.pfoot` |
| `src/components/layout.tsx` | `PageHeader` wraps actions under a long subtitle; `Panel` takes `outlined` | `.phead` |
| `src/components/data.tsx` | KPI tiles 44 px icon, 24 px value; bar chart in `sec-m` with the latest bar in `pri`; pipeline as one joined strip | `.kpi`, `.vbars`, `.pipe` |
| `src/components/controls.tsx` | Page search is a grey pill; segment filters are a grey track with the chosen option raised | `.srch`, `.seg` |
| `src/pages/overview/OverviewPage.tsx` | "Every request" and "Needs attention" use the outlined card | `card o` |

Checked side by side with the mockup at 1440 x 900 on Overview, Users and Audit log (light); dark mode checked on the console alone.

Known page-level differences left for the PR that puts each page on the real API: some
generated pages turned the mockup's filter rows into settings (for example Users saves its
search text with a PATCH), and tables show their own search box where the mockup has a page search.

## Backend each P0 screen needs

P0 admin scope is the 34 features in `docs/plans/03-utility-implementation-plan.pdf` (P0 key
features). Status: **live** (on main), **PR n** (open pull request), **todo**.

| Feature | Screen | Endpoint(s) | Status |
|---|---|---|---|
| AD-KN-17, KN-13 | Knowledge › Add documents, Quarantine | `/admin/v1/ingestions*` | live |
| AD-KN-01 | Knowledge › Collections | `GET /admin/v1/collections` | PR 202 |
| AD-KN-15 | Collection › Documents | `GET /admin/v1/collections/{id}/documents` | PR 202 |
| AD-US-28 (groups) | Users & access › Groups | `GET /admin/v1/groups` | PR 202 |
| AD-GW-10 | AI gateway › Request log | `GET /admin/v1/gateway/requests` | PR 202 |
| AD-SF-11 | Guardrails › Decision log | `GET /admin/v1/guardrails/decisions` | PR 202 |
| AD-MO-05 | Monitoring › Audit log | `GET /admin/v1/audit/events` | PR 202 |
| AD-SH-05 | Health footer | `GET /admin/v1/health` | PR 202 |
| AD-SH-01/02 | Shell: signed-in person, role-based menu | `GET /admin/v1/me` | PR 248 |
| AD-SH-11 | Overview KPIs and pipeline | `GET /admin/v1/overview` | PR 254 |
| AD-US-17 | Users & access › Admin roles (seeded) | `GET /admin/v1/roles` | todo |
| AD-US-28 | Directory and SSO (one OIDC provider, group mapping) | `GET /admin/v1/directory` | todo |
| AD-US-22 | Collection › Access, Document permissions | `GET/PUT /admin/v1/collections/{id}/access` | todo |
| AD-KN-02/03/10/12 | New collection wizard | `POST /admin/v1/collections` | todo |
| AD-KN-06 | Windows file share source | `POST /admin/v1/collections/{id}/sources` | todo |
| AD-SF-04 | Guardrails › Personal data (built-ins, read-only) | `GET /admin/v1/guardrails/pii` | todo |
| AD-GW-02 | Gateway › Models & routing (read-only) | `GET /admin/v1/gateway/routes` | PR 250 |
| AD-GW-11 | Gateway › Gateway policies (sovereign locked, 180-day retention fixed) | `GET /admin/v1/gateway/policies` | todo |
| AD-MD-01 | Models › Model register | `GET /admin/v1/models` | PR 250 |
| AD-AS-01/09 | Assistants › Library, Tests tab | `GET /admin/v1/assistants`, `/assistants/{id}/scorecard` | todo |
| AD-AS-11 | Promote with gate | `POST /admin/v1/assistants/{id}:promote` (ActionRequest, I-8) | todo |
| AD-PF-01/03/04/06 | Testing & release › gates, scorecard, test sets, runs | `GET /admin/v1/proof/*` | todo |
| AD-DP-01 | Deployment › Environment | `GET /admin/v1/deployment/environment` | todo |
| AD-PV-01 | Settings › Data & privacy retention (fixed) | `GET /admin/v1/settings/retention` | todo |

Every new endpoint goes into `contracts/openapi/admin.yaml` first, checks the console session
and role in `utinix.api.admin`, and requires the CSRF header on anything but GET.

## Flow parity (2026-12-21, branch `feat/AD-SH-02-mockup-flows`)

Goal: every click in the mockup does the same thing in the console. Each section got a
hand-owned contract (types in `src/api/types/<section>.ts`, endpoints in
`src/api/endpoints/<section>.ts`) and a computed mock in `src/mock-server/computed/<section>.ts`
that keeps state for the session (a full reload resets it). The generated JSON mocks for a
section were removed once its computed mock replaced them. All of this runs with mocks on only;
none of it is live until the backend endpoints exist.

| Section | What now works as in the mockup | Commit |
|---|---|---|
| Users & access | Departments, groups, permissions, admin roles, templates, document permissions and tester, reviews, delegations, joiners and leavers, requests, service accounts, sign-in conditions, users wizard and person page, vendors, external activity | 2b54313 to c0a6490 |
| Assistants | Library, assistant tabs, owner changes, tool library | f58d120 |
| Testing & release | Gates, scorecards, test sets, runs, review queue, playground | aa45f24 |
| Agents | Registry, policy, runs and kill switch, approvals, audit | 8b18dd0 |
| Workflows | Step builder, test run, publish, runs, tasks, start forms | 1eefc3c |
| Knowledge | Collections, six-step wizard, first read, documents, sources, quality, access, settings | 000fa02 |
| Guardrails | Check editor, decision details, masking tester, custom patterns, topic rails, policy approval, red team, maturity | b469775 |
| AI gateway | Routes, keys with a one-time secret, live API example, budgets, request log, policies | 08d511c |
| Models & GPUs | Register with approve and retire, add for review, pool panel, capacity planner, training jobs | d52aa89 |
| Monitoring & audit | Usage by period, value report, cost, trace by request ID, audit search and records, alerts and rules, feedback, evidence | a5f90a4 |
| Deployment | Environment, air-gap request, bundle upload and promote, key rotation, provenance, failover drill | 0638503 |
| Settings | Organisation, editions and support cases, branding preview and banners, retention, legal holds, eDiscovery, erasure, notifications, webhooks | f8981df |
| Integrations | Connector panel and token renewal, 149-connector catalogue with add, approval queue, channels, portal automation, MCP server review | 56a6943 |
| Overview | Side-panel shortcuts with counts | f1cb59a |

### Where the console is stricter than the mockup

These follow the invariants in `AGENTS.md`; the mockup does them in one click.

- **I-8 (approver is never the requester):** an assistant policy cannot be approved by the admin
  who changed it, and an integration approval cannot be approved by the person who asked for it.
- **I-9 (four-eyes policy changes):** a guardrail check or topic-rail change becomes a pending
  proposal that waits for sign-off instead of applying at once. Air-gap changes, eDiscovery
  searches and data erasure also wait for a second approver.
- **I-6 (no unmask path):** the Personal data page no longer describes an unmask action.
- **I-10 (secrets):** gateway key secrets come from `crypto.getRandomValues` (128 bits) and are
  shown once.
- **I-11 (180-day logs):** audit retention cannot be set below 180 days.
- **Banned `requests`:** the Python snippet on the gateway's API example uses `httpx`.
- Webhooks, connectors and MCP servers accept `https://` addresses only.

### Bugs in the mockup that the console does not copy

- **Gateway › Request log:** a later script reuses the name `D.requests` for access requests, so
  the mockup's log shows the wrong rows. The console uses the request-log data the mockup meant.
- **Integrations › Channels:** a later script reuses `D.channels` for consumer channels, so the
  mockup lists Website chat, WhatsApp, the consumer app and IVR with their columns shifted. The
  console lists the seven staff channels the page was written for.

### Merging with the backend PRs

PRs 202, 248, 250 and 254 put some of these pages on the real API through `src/api/live`. They
touch the same page files (Collections, Documents, Groups, Request log, Decision log, Audit log,
Overview, Models, Routing), so merging either way needs a hand merge: keep this branch's flows,
and switch each page's reads to the live client where its route is in `liveRoutes`.


## Draft contract (2026-12-21)

`contracts/openapi/admin.yaml` now declares every endpoint the console calls, as a draft
(`0.1.0-draft`): the four built ingestion paths unchanged, plus 328 operations on 281 paths,
tagged by owning layer. Schemas come from `src/api/types` (camelCase, as the console sends them);
the header lists the rules every operation follows (CSRF, Idempotency-Key, If-Match, cursor
pages, problem+json). Two console fields were renamed so no schema carries an identity-shaped
property (the backend's I-2 contract test): `AuditRow.actor` is now `actorName` and
`WfTask.user` is now `userName`. Layer owners review their tag and change the contract first;
the console follows.


## Mockup of 22 Dec 2026 and the "Utinix Admin" menu sheet (branch `feat/AD-SH-03-mockup-dec22`)

The 22 Dec mockup reworks three areas; the menu sheet ("information vs development") marks which
pages are view only. This branch brings the console in line with both. The comparison report is
the "Sir's admin mockup: 22 Dec changes vs our console" artifact.

### View only, as the sheet marks them

- **Deployment** (environment, network, updates, keys, backups): a lock line says changes are made
  by IT infrastructure under the change process. Removed: air-gap request, bundle upload and
  promote, key rotation and secret policy, failover drill (six endpoints). Keys show "Next
  rotation" (Overdue or by vault policy) instead of a Rotate button.
- **Models & GPUs**: register, origin policy, serving, capacity and adapters show what is there
  and how it got there (review steps or the approval record, routes, benchmarks; adapters with
  their data source, cleaning, split, run, results and where used). Removed: model actions and
  submissions, origin-policy edits, pool actions, new adapter jobs, health checks and sizing
  notes (seven endpoints). The capacity planner stays as a what-if.
- **External activity**: no "Block for 24 hours". **Staff feedback**: "Add to tests" opens Test sets.

### Connectors replace the tool library

One model for every place a system's tools are used (prototype `conn.js`, `p18.js`):

1. Connect a system once (catalogue or custom MCP). Utinix finds its tools and sorts them: read
   tools on, writes ask the person first, risky tools off. Custom MCP tools all start off.
2. Give the connector to an assistant, an agent, all staff, a group or a person, with all tools
   (including ones IT turns on later) or selected tools. One dialog does this everywhere.
3. People just ask. Every call runs as the person asking (I-2); writes still need their
   confirmation and approval (I-8).

Pages: Integrations › Connectors (list), a connector page with Tools, Who has it and Settings
(account it uses, what happens to tools found later, Disconnect), All tools, the Connectors tab on
an assistant, Agents › Connectors plus a card on each agent, connectors on the group panel, and
"Connectors and tools" on a person's Access tab. A tool switched off on its connector stops
everywhere at once; risky tools always ask and never run unattended; only writes can be allowed
for level 3–4 agents. A shared (service-level) account given with all tools to more than 500
people shows a warning.

API (layer relay): `connectors.*`, 15 operations under `/admin/v1/connectors`,
`/connector-tools`, `/connector-grants`, `/agent-connectors` and `/users/{id}/connectors`.
Removed: the tool library (`integrations.getToolLibrary`, create, update, decide request),
assistant tools (add, update, remove, request) and `agents.getToolPermissions`.
`integrations.getConnector` is now `integrations.getInstalledSystem`: it only serves systems that
make no tools (sign-in, knowledge source, log export).

### Knowledge: copy and index only

- **Knowledge › Sources**: each source system (SharePoint, Google Drive, file share, e-Office,
  Documentum, ServiceNow knowledge, websites) is connected once with a read-only account; test
  access, change the sign-in, disconnect. The secret goes to the secrets vault and is never
  returned (`KnowledgeSourceConnect.secret` is write-only). API: `knowledge.listKnowledgeSources`,
  `testKnowledgeSource`, `connectKnowledgeSource`, `disconnectKnowledgeSource`.
- **Who can find a collection** is one setting, shown both in Document permissions and on the
  collection's Access tab: mirror the source's permissions (checked every 15 minutes), all staff,
  groups or named people, and whether people can search it in their own chats (never for
  confidential ones). `CollectionAccess` gains `mirror`, `canMirror`, `ownChats`.
- **Assistants and collections**, one list both ways: an assistant's Knowledge tab shows "Who can
  find it"; a collection's overview lists the assistants using it, with "Use in an assistant".
- Two collections from the chat app are added (Billing exception codes, Meter reading SOPs) and
  source names follow the mockup.
- The feature "Add personal connectors" is now "Add their own connectors to assistants they build".

### Open flows, with the suggestion this branch follows

1. Who reviews new tools: the Integrations admin; risky tools need a second admin.
2. Who may remove a connector given to a person: admins only, recorded in the audit log.
3. Per-assistant tool limits are dropped; one daily limit per tool stays, set on the connector.
