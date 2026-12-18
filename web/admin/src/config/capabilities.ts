// Which console pages run on a real backend today (web/AGENTS.md "Hidden, not mocked", #54).
// With mocks off, every other page is hidden from the menu and its route answers "not found"
// until its layer builds the endpoints in contracts/openapi/admin.yaml. Server-side capability
// flags replace this list when Keystone serves them.

/** Mock Service Worker answers the admin API (development, or a build made for a demo). */
export const mocksOn: boolean = __API_MOCKS__;

/** Routes backed by real /admin/v1 endpoints. */
const liveRoutes: readonly string[] = ["/knowledge/ingestions", "/knowledge/quarantine"];

export const isLive = (path: string): boolean => mocksOn || liveRoutes.includes(path);

/** Where "/" goes when the overview is hidden. */
export const firstLiveRoute = liveRoutes[0] ?? "/";
