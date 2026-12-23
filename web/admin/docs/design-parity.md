# Admin console: design parity with the mockup

The reference design is MD sir's static admin mockup (Amplify app `utinix-admin`, branch `main`,
<https://main.d35r2uagwjy2fe.amplifyapp.com>). Its look is defined by `css/app.css` and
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
| DM Sans from Google Fonts | Noto Sans, self-hosted (`@utinix/design`) | DNR-103: no Google Fonts; Noto covers Hindi and Bengali |
| Hard-coded person "Arjun Kumar", environment menu, "Sovereign mode" chip | Shown only on mocks | I-2 and issue 54: identity comes from the session; the rest waits for Keystone and Pulse |
| Panel shortcuts with counts (approvals, alerts, requests) | Not shown | The counts need endpoints that are not P0; added with them |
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
