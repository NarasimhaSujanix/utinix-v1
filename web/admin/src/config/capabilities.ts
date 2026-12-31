// Which console pages run on a real backend today (web/AGENTS.md "Hidden, not mocked", #54).
// With mocks off, every other page is hidden from the menu and its route answers "not found"
// until its layer builds the endpoints in contracts/openapi/admin.yaml. Server-side capability
// flags replace this list when Keystone serves them.

/** Mock Service Worker answers the admin API (development, or a build made for a demo). */
export const mocksOn: boolean = __API_MOCKS__;

/** The AI gateway pages show demo data: mocks on, unless VITE_GATEWAY_LIVE=1 asks for the real API
 *  for those pages while every other page keeps its demo data. */
export const gatewayMock: boolean = mocksOn && !__GATEWAY_LIVE__;

/** The sign-in screens have the picture on the left, as Keycloak's and the chat app's do
 *  (VITE_FEATURE_SIGN_IN_LAYOUT=1, docs/flags.md). Off: the centred screens. */
export const signInLayout: boolean = __SIGN_IN_LAYOUT__;

/**
 * Routes backed by real /admin/v1 endpoints, as route patterns. The first is where "/" goes. The
 * collection page is live on its overview and documents tabs only; its other tabs are not built.
 */
const liveRoutes: readonly string[] = [
  "/knowledge/collections",
  "/knowledge/new",
  "/collection/:id",
  "/collection/:id/overview",
  "/collection/:id/documents",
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
const liveWrites: readonly string[] = [];

export const canWrite = (ep: { id: string }): boolean => (ep.id.startsWith("gateway.") ? gatewayMock : mocksOn) || liveWrites.includes(ep.id);

/** Where "/" goes when the overview is hidden. */
export const firstLiveRoute = liveRoutes[0] ?? "/";
