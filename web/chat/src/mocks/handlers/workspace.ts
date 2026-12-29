import { http, HttpResponse } from "msw";
import { apiBase } from "config";
import { workspaces, workspaceState } from "data/workspaces";
import { users } from "data/users";
import { models } from "data/models";
import { styles } from "data/styles";
import { suggestions } from "data/suggestions";
import { banners } from "data/banners";

const api = (p: string): string => `${apiBase}${p}`;

export const workspaceHandlers = [
  // Plain array, matching `listWorkspaces()` in services/api/workspace.ts.
  http.get(api("/workspaces"), () => HttpResponse.json(workspaces)),
  http.get(api("/workspaces/:id"), ({ params }) => {
    const ws = workspaces.find((w) => w.id === params.id);
    return ws ? HttpResponse.json(ws) : new HttpResponse(null, { status: 404 });
  }),
  http.post(api("/workspaces/:id\\:switch"), ({ params }) => {
    const ws = workspaces.find((w) => w.id === params.id);
    if (!ws) return new HttpResponse(null, { status: 404 });
    workspaceState.activeId = ws.id;
    return HttpResponse.json({ ok: true, activeWorkspaceId: ws.id });
  }),
  http.get(api("/workspaces/:id/suggestions"), () => HttpResponse.json(suggestions)),
  http.get(api("/workspaces/:id/banners"), () => HttpResponse.json(banners)),
  http.get(api("/workspaces/:id/members"), () =>
    HttpResponse.json({ members: users.map((u) => ({ user: u, role: u.role ?? "member" })) }),
  ),
  http.get(api("/workspaces/:id/models"), () => HttpResponse.json({ models })),
  // GET /api/v1/models: the composer's menu (ADR 0030). The mock serves our own model only.
  http.get(api("/models"), () => HttpResponse.json(models.filter((m) => m.id === "reason"))),
  http.get(api("/workspaces/:id/styles"), () => HttpResponse.json({ styles })),
  http.get(api("/workspaces/:id/policies"), () =>
    HttpResponse.json({
      publishScopes: ["workspace", "org"],
      requireSecondApproverINR: 10_000,
      maxUploadMB: 25,
      research: { enabled: true, monthlyLimit: 25 },
      allowCodeExec: true,
      blockedConnectors: [],
    }),
  ),
];
