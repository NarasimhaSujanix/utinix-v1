// Mock Service Worker handlers: one per endpoint in the registry, answered from the shared demo model
// (./computed, ./model) where one is written, otherwise from src/mocks/*.json.
// Changes (PATCH) are kept in memory until the page reloads, so toggles stick while you click around.
import { delay, http, HttpResponse, type HttpHandler } from "msw";
import type { EndpointMeta } from "../api/endpoint";
import { endpoints } from "../api/registry";
import { servedByMock } from "../config/capabilities";
import type { ActionResult } from "../api/types/common";
import { Problem, computed } from "./computed";
import { jsonActions } from "./jsonActions";

const files = import.meta.glob<unknown>("../mocks/**/*.json", { eager: true, import: "default" });
const store = new Map<string, unknown>();

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === "object" && v !== null && !Array.isArray(v);

/** The mock file's data, copied once so edits never touch the module. */
function load(file: string): unknown {
  if (!store.has(file)) store.set(file, structuredClone(files[`../mocks/${file}`]));
  return store.get(file);
}

/** Detail mocks are keyed by the first path parameter (a user id, an assistant id, …). */
function scoped(ep: EndpointMeta, params: Record<string, string | readonly string[] | undefined>): unknown {
  if (!ep.mock) return undefined;
  const data = load(ep.mock);
  const key = ep.pathParams?.[0];
  if (!key || key === "id") return data;
  const value = params[key];
  return isObj(data) && typeof value === "string" ? data[value] : undefined;
}

const notFound = (ep: EndpointMeta) =>
  HttpResponse.json({ type: "about:blank", title: "Not found", status: 404, code: "not_found", detail: `No mock data for ${ep.id}` }, { status: 404 });

/** `/admin/v1/users/{userId}` → `/admin/v1/users/:userId` */
const mswPath = (path: string) => path.replace(/\{(\w+)\}/g, ":$1");

function handler(ep: EndpointMeta): HttpHandler {
  const method = ep.method.toLowerCase() as "get" | "post" | "put" | "patch" | "delete";
  return http[method](mswPath(ep.path), async ({ params, request }) => {
    await delay(150);
    const p = params as Record<string, string>;

    const compute = computed[ep.id];
    if (compute) {
      const body = ep.method === "GET" ? undefined : await request.json().catch(() => undefined);
      try {
        return HttpResponse.json(compute({ params: p, body, query: new URL(request.url).searchParams }) as Json);
      } catch (e) {
        if (!(e instanceof Problem)) throw e;
        return HttpResponse.json({ type: "about:blank", title: e.message, status: e.status, code: e.code, detail: e.message }, { status: e.status });
      }
    }

    const effect = jsonActions[ep.id];
    if (effect) return HttpResponse.json(effect(load, p, ep.method === "GET" ? undefined : await request.json().catch(() => undefined)));

    if (ep.kind === "action") {
      const result: ActionResult = { ok: true, message: `${ep.summary.replace(/^"([^"]+)".*$/, "$1")}: done` };
      return HttpResponse.json(result);
    }

    const data = scoped(ep, p);
    if (data === undefined) return notFound(ep);

    if (ep.kind === "update") {
      const patch = (await request.json()) as Json;
      if (ep.pathParams?.includes("id") && isObj(data) && Array.isArray(data.items)) {
        // one row of a list
        const row = (data.items as Json[]).find((r) => r.id === p.id);
        if (!row) return notFound(ep);
        Object.assign(row, patch);
        return HttpResponse.json(row);
      }
      if (isObj(data)) {
        const settings = isObj(data.settings) ? data.settings : (data.settings = {});
        Object.assign(settings, patch);
        return HttpResponse.json(settings);
      }
      return notFound(ep);
    }

    return HttpResponse.json(data as Json);
  });
}

// Paths without parameters first, so /admin/v1/agents/overview/summary wins over /admin/v1/agents/{agentId}/...
export const handlers = [...endpoints]
  // With VITE_GATEWAY_LIVE=1 or VITE_GUARDRAILS_LIVE=1 those pages read the real API, so no handler answers for them.
  .filter((ep) => servedByMock(ep.id))
  .sort((a, b) => Number(a.path.includes("{")) - Number(b.path.includes("{")))
  .map(handler);
