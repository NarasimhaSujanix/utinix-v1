import { http, HttpResponse } from "msw";
import { apiBase } from "config";
import { filterProjects } from "data/projects";
import { filterArtifacts, toArtifactListItem } from "data/artifacts";
import { listAssistantCards } from "data/assistants";
import { mockAgents, toAgentCard } from "data/agents";
import { mockKnowledge, toKnowledgeItem } from "data/knowledge";
import { listConnectors } from "data/connectors";
import { listScheduled } from "data/scheduled";
import { mockNotifications } from "data/notifications";

export const resourceHandlers = [
  // Projects (list root only; detail/sub-resources live in projects.ts)
  http.get(`${apiBase}/projects`, ({ request }) => {
    const url = new URL(request.url);
    return HttpResponse.json({ items: filterProjects(url.searchParams.get("tab"), url.searchParams.get("q")) });
  }),

  // Artifacts (list root only; detail/sub-resources live in artifacts.ts)
  http.get(`${apiBase}/artifacts`, ({ request }) => {
    const url = new URL(request.url);
    const items = filterArtifacts(url.searchParams.get("type"), url.searchParams.get("scope"), url.searchParams.get("q"));
    return HttpResponse.json({ items: items.map(toArtifactListItem) });
  }),

  // Assistants (list root only; detail/sub-resources live in assistants.ts)
  http.get(`${apiBase}/assistants`, ({ request }) =>
    HttpResponse.json({ items: listAssistantCards(new URL(request.url).searchParams) }),
  ),

  // Agents (list root only; detail, templates and runs live in agents.ts)
  http.get(`${apiBase}/agents`, () => HttpResponse.json({ items: mockAgents.map(toAgentCard) })),

  // Knowledge (list root only; detail/sub-resources live in knowledge.ts)
  http.get(`${apiBase}/knowledge`, ({ request }) => {
    const q = (new URL(request.url).searchParams.get("q") ?? "").trim().toLowerCase();
    const items = mockKnowledge
      .filter((k) => q === "" || k.name.toLowerCase().includes(q) || k.dept.toLowerCase().includes(q))
      .map((k) => toKnowledgeItem(k, false));
    return HttpResponse.json(items); // a plain list, as in chat.yaml
  }),

  // Connectors (list root only; detail and actions live in connectors.ts)
  http.get(`${apiBase}/connectors`, ({ request }) =>
    HttpResponse.json({ items: listConnectors(new URL(request.url).searchParams.get("category")) }),
  ),

  // Scheduled (list root only; detail and actions live in scheduled.ts)
  http.get(`${apiBase}/scheduled`, ({ request }) =>
    HttpResponse.json({ items: listScheduled(new URL(request.url).searchParams.get("tab") ?? "active") }),
  ),

  // Notifications
  http.get(`${apiBase}/notifications`, () => HttpResponse.json({ items: mockNotifications })),

  // Actions
  http.post(`${apiBase}/actions/:id\\:decide`, () => HttpResponse.json({ ok: true })),
];
