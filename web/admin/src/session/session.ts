// Who the console shows as signed in, worked out from GET /api/v1/me. Pure, so it is unit tested
// without a browser. The console's roles are Keystone's role table (keystone/access.py).
import { ApiError } from "../api/client";
import type { Me } from "../api/live/me";

/** Console roles, most powerful first: the first one held names the person in the header. */
const ROLE_LABELS: readonly (readonly [string, string])[] = [
  ["platform_admin", "Platform admin"],
  ["security_admin", "Security admin"],
  ["knowledge_owner", "Knowledge owner"],
  ["assistant_owner", "Assistant owner"],
  ["auditor", "Auditor"],
  ["budget_owner", "Budget owner"],
];

export const NO_ADMIN_ROLE = "No admin role";

/** The label of the most powerful console role in `roles`, or "No admin role". */
export function roleLabel(roles: readonly string[]): string {
  return ROLE_LABELS.find(([role]) => roles.includes(role))?.[1] ?? NO_ADMIN_ROLE;
}

export const hasAdminRole = (roles: readonly string[]): boolean => roleLabel(roles) !== NO_ADMIN_ROLE;

/** "Arjun Kumar" → "AK", "asha" → "A". */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const first = words[0]?.[0] ?? "";
  const last = words.length > 1 ? (words[words.length - 1]?.[0] ?? "") : "";
  return (first + last).toUpperCase() || "?";
}

/** Keystone's console sign-in, coming back to `returnTo` (a path on this site). */
export function signInHref(returnTo: string, level?: "phr"): string {
  const q = new URLSearchParams({ app: "console", return_to: returnTo });
  if (level) q.set("level", level);
  return `/auth/login?${q.toString()}`;
}

export interface Person {
  name: string;
  short: string;
  role: string;
}

export type Session =
  | { state: "loading" }
  /** No session: the sign-in screen. */
  | { state: "signed-out" }
  /** Signed in to the staff workspace, whose session cannot reach the admin routes. */
  | { state: "workspace"; person: Person }
  /** Signed in to the console without a console role. `withheld` roles need a stronger sign-in. */
  | { state: "no-role"; person: Person; withheld: string[] }
  | { state: "admin"; person: Person }
  /** Mocks on and no real API behind /me: the demo identity, as before. */
  | { state: "demo"; person: Person }
  /** Mocks off and /me failed for another reason than a missing session. */
  | { state: "error"; error: Error };

export const DEMO_PERSON: Person = { name: "Arjun Kumar", short: "AK", role: "Platform admin" };

const person = (me: Me): Person => {
  const name = me.user.name || me.user.id;
  return { name, short: initials(name), role: roleLabel(me.flags?.roles ?? []) };
};

/**
 * The session from the /me query. With mocks on, real /me wins whenever it answers: a 200, or
 * the API's own 401 (code `unauthenticated`). Anything else, such as no API, Prism refusing for
 * a missing cookie, or a 404, keeps the demo identity so the MSW demo still works.
 */
export function resolveSession(query: { me?: Me | undefined; error?: Error | null | undefined; pending: boolean }, mocks: boolean): Session {
  const { me, error } = query;
  if (error) {
    const signedOut = error instanceof ApiError && error.status === 401;
    if (mocks) return signedOut && error.code === "unauthenticated" ? { state: "signed-out" } : { state: "demo", person: DEMO_PERSON };
    return signedOut ? { state: "signed-out" } : { state: "error", error };
  }
  if (query.pending || !me) return { state: "loading" };
  const p = person(me);
  const flags = me.flags;
  if (flags && flags.app !== "console") return { state: "workspace", person: p };
  if (!hasAdminRole(flags?.roles ?? [])) return { state: "no-role", person: p, withheld: (flags?.withheld_roles ?? []).filter((r) => hasAdminRole([r])) };
  return { state: "admin", person: p };
}
