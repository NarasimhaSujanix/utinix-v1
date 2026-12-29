// Which console pages run on a real backend today (web/AGENTS.md "Hidden, not mocked", #54).
// With mocks off, every other page is hidden from the menu and its route answers "not found"
// until its layer builds the endpoints in contracts/openapi/admin.yaml. Server-side capability
// flags replace this list when Keystone serves them.

/** Mock Service Worker answers the admin API (development, or a build made for a demo). */
export const mocksOn: boolean = __API_MOCKS__;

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

/** Where "/" goes when the overview is hidden. */
export const firstLiveRoute = liveRoutes[0] ?? "/";
