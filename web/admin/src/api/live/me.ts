// Who is signed in (GET /api/v1/me) and signing out (POST /auth/logout), Keystone.
// Like ./collections, these are not in the mock registry: they always reach the real API, even
// with mocks on. Types mirror `Me` and `signOut` in contracts/openapi/chat.yaml by hand; keep
// them in step with the YAML. Identity comes from the session cookie only (I-2); nothing here is
// kept in web storage (I-3).
import { apiFetch } from "../client";

/** `Me.user` (UserRef). `role` is the chat app's coarse role, not the console's roles. */
export interface MeUser {
  id: string;
  name: string;
  email?: string;
  dept?: string;
  role?: "workspace-admin" | "org-admin" | "member";
}

/** `Me.flags`: always all six fields; a flag the backend cannot answer is an empty array. */
export interface MeFlags {
  groups: string[];
  /** Roles in force for this session. Roles that need a stronger sign-in are in `withheld_roles`. */
  roles: string[];
  /** A workspace session cannot reach the admin routes: they need app=console (ADR 0011). */
  app: "workspace" | "console";
  level: "pwd" | "mfa" | "phr";
  permissions: string[];
  withheld_roles: string[];
}

export interface Me {
  user: MeUser;
  flags?: MeFlags;
}

/** 200 from POST /auth/logout. `logout_url` ends the identity provider's session too. */
export interface SignedOut {
  logout_url?: string;
}

export const meKeys = { me: ["me"] as const };

/** The signed-in person, or an ApiError: 401 `unauthenticated` when there is no session. */
export const getMe = () => apiFetch<Me>("GET", "/api/v1/me");

/** Clears the session cookies. Sends the CSRF token, as every POST does (src/api/client.ts). */
export const signOut = () => apiFetch<SignedOut>("POST", "/auth/logout");
