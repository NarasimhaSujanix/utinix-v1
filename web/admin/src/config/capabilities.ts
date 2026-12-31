// Which console pages run on a real backend today (web/AGENTS.md "Hidden, not mocked", #54).
// With mocks off, every other page is hidden from the menu and its route answers "not found"
// until its layer builds the endpoints in contracts/openapi/admin.yaml. Server-side capability
// flags replace this list when Keystone serves them.

/** Mock Service Worker answers the admin API (development, or a build made for a demo). */
export const mocksOn: boolean = __API_MOCKS__;

/** The AI gateway pages show demo data: mocks on, unless VITE_GATEWAY_LIVE=1 asks for the real API
 *  for those pages while every other page keeps its demo data. */
export const gatewayMock: boolean = mocksOn && !__GATEWAY_LIVE__;

/** What the Personal data and Topic rails pages read from Shield (AD-SF-04/05/07). With
 *  VITE_GUARDRAILS_LIVE=1 the real API answers them while every other page keeps its demo data. */
const guardrailsReads: readonly string[] = ["guardrails.listPii", "guardrails.maskSample", "guardrails.listTopicRails"];

/** The two pages' changes wait for stored four-eyes ChangeRequests (I-9): demo only, never live. */
const guardrailsDemoWrites: readonly string[] = ["guardrails.addPiiPattern", "guardrails.proposeTopicRail"];

/** The Personal data and Topic rails pages show demo data: mocks on, unless VITE_GUARDRAILS_LIVE=1. */
export const guardrailsMock: boolean = mocksOn && !__GUARDRAILS_LIVE__;

/** Whether Mock Service Worker answers an endpoint, given which pages read the real API. */
export const servedByMock = (id: string, live = { gateway: __GATEWAY_LIVE__, guardrails: __GUARDRAILS_LIVE__ }): boolean =>
  !(live.gateway && id.startsWith("gateway.")) && !(live.guardrails && guardrailsReads.includes(id));

/** The sign-in screens have the picture on the left, as Keycloak's and the chat app's do
 *  (VITE_FEATURE_SIGN_IN_LAYOUT=1, docs/flags.md). Off: the centred screens. */
export const signInLayout: boolean = __SIGN_IN_LAYOUT__;

/**
 * Routes backed by real /admin/v1 endpoints, as route patterns. The first is where "/" goes. The
 * collection page is live on its overview, documents and reading quality tabs only; its other
 * tabs are not built.
 */
const liveRoutes: readonly string[] = [
  "/knowledge/collections",
  "/knowledge/new",
  "/collection/:id",
  "/collection/:id/overview",
  "/collection/:id/documents",
  "/collection/:id/quality",
  "/knowledge/ingestions",
  "/knowledge/quality",
  "/knowledge/quarantine",
  // AI gateway (Conduit): read routes only, through src/api/live/gateway.ts.
  "/gateway/overview",
  "/gateway/routing",
  "/gateway/budgets",
  "/gateway/keys",
  "/gateway/requests",
  "/gateway/policies",
  // Guardrails (Shield): read routes only; the pages' shapes are the backend's.
  "/guardrails/pii",
  "/guardrails/topics",
];

/** A route pattern against a pattern or a real path: `:name` stands for one non-empty segment. */
export function matchesRoute(pattern: string, path: string): boolean {
  const want = pattern.split("/");
  const got = path.split("/");
  return want.length === got.length && want.every((seg, i) => (seg.startsWith(":") ? (got[i] ?? "") !== "" : seg === got[i]));
}

/** Takes a route pattern (`/collection/:id`) or a path (`/collection/c-1`). */
export const isLiveRoute = (path: string): boolean => liveRoutes.some((pattern) => matchesRoute(pattern, path));

export const isLive = (path: string): boolean => mocksOn || isLiveRoute(path);

/** Change endpoints (PATCH, POST) the backend serves. With mocks off, controls bound to any other
 *  endpoint show their value read-only and action buttons are hidden ("Hidden, not mocked"). Gateway
 *  changes wait for the four-eyes ChangeRequest flow (I-9) and the ActionRequest flow (I-8). */
const liveWrites: readonly string[] = ["guardrails.maskSample"]; // a preview: nothing is stored

export const canWrite = (ep: { id: string }): boolean =>
  (ep.id.startsWith("gateway.") ? gatewayMock : guardrailsDemoWrites.includes(ep.id) ? guardrailsMock : mocksOn) || liveWrites.includes(ep.id);

/** Where "/" goes when the overview is hidden. */
export const firstLiveRoute = liveRoutes[0] ?? "/";
