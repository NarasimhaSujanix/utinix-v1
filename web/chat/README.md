# @utinix/chat

Staff chat SPA — React 19 + Vite + MUI 9. Owned by the Converse chat team
(`@SujanixPvtLtd/converse-chat`).

> **Scaffold status:** this app follows [ADR 0019](../../docs/adr/0019-chat-scaffold-aurora-mui.md).
> Surfaces without a backend yet (projects, artifacts, assistants beyond gallery, agents,
> tasks, connectors, scheduled, and changing Knowledge) are backed by MSW mocks under the
> `VITE_FEATURE_MOCK=1` flag — the ADR waives DNR-06 for this scaffold PR only.

## Run

```bash
pnpm install
pnpm --filter @utinix/chat dev   # http://localhost:5173
```

In dev, MSW intercepts `/api/*`. To proxy to the Prism mock of the OpenAPI contract
instead, start Prism (`make mock-api` from the repo root) and set
`VITE_FEATURE_MOCK=0` in `.env.development`.

A mock build (`VITE_FEATURE_MOCK=1`) starts MSW only on `localhost`. Served from any other host it
shows a message and does not start. The public Amplify demo is built with
`VITE_FEATURE_MOCK_PUBLIC=1` as well, which allows any host. A build without `VITE_FEATURE_MOCK`
contains no mock code at all (`scripts/check-no-mock.mjs` fails the build otherwise).

`VITE_ADMIN_URL` is where the "Admin console" links go (a plain same-tab link). It defaults to
`/admin`, for production where both apps share one origin. In dev and on the LAN the console is its
own app, so set it there, e.g. `VITE_ADMIN_URL=https://192.168.0.127:5444`. The links show only to
people whose `/me` roles (in force or withheld) include `platform_admin`, `knowledge_owner` or
`auditor`.

## Structure (follows Aurora Vite v2.3.0, adapted)

```
src/
  main.tsx          # mounts providers in order, bootstraps MSW
  App.tsx           # auth tree + outlet
  config.ts         # brand tokens, feature flags, initial config
  providers/        # Settings, Theme, Auth, Chat, Notistack, Breakpoints, SettingsPanel
  routes/           # paths.ts, sitemap.ts, router.tsx — one source of truth for nav
  layouts/          # main-layout with rail, section panel, topbar
  pages/            # one file (or folder) per route leaf
  components/
    sections/       # feature-scoped views (chat, projects, artifacts, …)
    common/         # Rail, SectionPanel, Topbar, DensityCard, …
    blocks/         # typed renderers for every block_type in contracts/blocks
    base/           # Iconify, SimpleBar, Avatar, EmptyState, …
  services/
    axios/          # withCredentials; no Authorization header (BFF cookie, I-3)
    swr/            # fetcher, hooks per area
    api/            # per-area endpoint modules (temporary; replaced by generated client)
  mocks/
    handlers/       # MSW route handlers mirroring OpenAPI
    seed/           # per-area seed fixtures (ported from utinix-mockups/utinix-chat)
    start.ts        # loads worker only when VITE_FEATURE_MOCK=1, on localhost (host.ts)
  data/             # shared seed data (users, workspaces, models, styles)
  theme/            # MUI theme factory + per-component overrides + utinix palette
  lib/              # pure helpers (date, text, highlight, …)
  hooks/            # useSettings, useAuth, useChat, useRail, …
  types/            # app-wide TS types
```

## Rules

- No `localStorage` / `sessionStorage` (ESLint-enforced, I-3). UI prefs go through
  `/me/appearance`. We cache them in `SettingsProvider` state only.
- No `dangerouslySetInnerHTML` (ESLint-enforced). The mockup's HTML-string blocks
  are parsed into typed React trees by `components/blocks/`.
- Every generated route is accessible: keyboard flow + axe clean.
- Noto Sans is self-hosted via `@utinix/design/tokens.css` (DNR-103).

## Two parallel chat subsystems (scaffold-only duplication)

During the scaffold pass we produced two chat renderers; the router wires in the
minimal REST version. Both coexist and compile in this PR; the Converse chat team
will pick one and delete the other in the P0 cleanup PR.

| | Minimal (router active) | Rich (opt-in) |
|---|---|---|
| Composer | `components/chat/Composer.tsx` | `components/sections/chat/Composer.tsx` |
| Conversation | `pages/chat/ChatPage.tsx` | `pages/ConversationPage.tsx` via `layouts/ChatLayout.tsx` |
| Block renderer | `components/chat/BlockRenderer.tsx` (12 types) | `components/blocks/BlockRenderer.tsx` (29 types) |
| Transport | REST (`messagesApi.send`) | SSE (`sendMessage` with `openSse`) |
| State | SWR revalidate | `ChatProvider` reducer |

To flip the router, change `pages/chat/ChatPage` → `pages/ConversationPage` and
`pages/chat/NewChatPage` → `pages/HomePage` in `src/routes/router.tsx`, add
`ChatProvider` + `SettingsPanelProvider` to `main.tsx`, and wrap the
`/chat/:id` route in `layouts/ChatLayout`.

## API handoff

See [`docs/plans/04-chat-api-inventory.md`](../../docs/plans/04-chat-api-inventory.md)
for the full endpoint list the Weave team is implementing against, and
[`contracts/openapi/chat.yaml`](../../contracts/openapi/chat.yaml) for the formal
binding (both land in the same PR as this scaffold).
