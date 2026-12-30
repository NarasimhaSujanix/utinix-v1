import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { Me, MeFlags } from "../api/live/me";
import { DEMO_PERSON, initials, resolveSession, roleLabel, signInHref } from "./session";

const flags = (over: Partial<MeFlags> = {}): MeFlags => ({ groups: [], roles: [], app: "console", level: "mfa", permissions: [], withheld_roles: [], ...over });
const me = (over: Partial<MeFlags> = {}, name = "Asha Patnaik"): Me => ({ user: { id: "u-1", name }, flags: flags(over) });
const unauthenticated = new ApiError(401, { code: "unauthenticated", title: "Sign in first" });

describe("roleLabel", () => {
  it("names the most powerful console role held", () => {
    expect(roleLabel(["auditor", "platform_admin"])).toBe("Platform admin");
    expect(roleLabel(["knowledge_owner"])).toBe("Knowledge owner");
    expect(roleLabel(["auditor"])).toBe("Auditor");
  });

  it("says so when no console role is held", () => {
    expect(roleLabel([])).toBe("No admin role");
    expect(roleLabel(["employee"])).toBe("No admin role");
  });
});

describe("initials and sign-in link", () => {
  it("takes the first and last initials", () => {
    expect(initials("Arjun Kumar")).toBe("AK");
    expect(initials("  asha  ")).toBe("A");
    expect(initials("Asha Rani Patnaik")).toBe("AP");
    expect(initials("")).toBe("?");
  });

  it("starts a console sign-in that comes back to the page", () => {
    expect(signInHref("/knowledge/collections?x=1")).toBe("/auth/login?app=console&return_to=%2Fknowledge%2Fcollections%3Fx%3D1");
    expect(signInHref("/", "phr")).toBe("/auth/login?app=console&return_to=%2F&level=phr");
  });
});

describe("resolveSession, mocks off", () => {
  it("is loading until /me answers", () => {
    expect(resolveSession({ pending: true }, false)).toEqual({ state: "loading" });
  });

  it("is signed out on a 401", () => {
    expect(resolveSession({ error: unauthenticated, pending: false }, false)).toEqual({ state: "signed-out" });
    expect(resolveSession({ error: new ApiError(401, {}), pending: false }, false)).toEqual({ state: "signed-out" });
  });

  it("shows the real person and role for an admin", () => {
    expect(resolveSession({ me: me({ roles: ["knowledge_owner"] }), pending: false }, false)).toEqual({
      state: "admin",
      person: { name: "Asha Patnaik", short: "AP", role: "Knowledge owner" },
    });
  });

  it("stops a console session without a console role, and names roles that need a stronger sign-in", () => {
    const s = resolveSession({ me: me({ roles: [], withheld_roles: ["platform_admin"] }), pending: false }, false);
    expect(s).toEqual({ state: "no-role", person: { name: "Asha Patnaik", short: "AP", role: "No admin role" }, withheld: ["platform_admin"] });
  });

  it("asks a workspace session to sign in to the console, whatever its roles", () => {
    expect(resolveSession({ me: me({ app: "workspace", roles: ["platform_admin"] }), pending: false }, false).state).toBe("workspace");
  });

  it("reports other failures instead of pretending to be signed in", () => {
    const error = new ApiError(503, { code: "unavailable" });
    expect(resolveSession({ error, pending: false }, false)).toEqual({ state: "error", error });
  });
});

describe("resolveSession, mocks on", () => {
  it("keeps the demo identity when no real API answers /me", () => {
    expect(resolveSession({ error: new ApiError(502, {}), pending: false }, true)).toEqual({ state: "demo", person: DEMO_PERSON });
    expect(resolveSession({ error: new TypeError("Failed to fetch"), pending: false }, true)).toEqual({ state: "demo", person: DEMO_PERSON });
    // Prism refusing for a missing cookie is not the API's own 401.
    expect(resolveSession({ error: new ApiError(401, {}), pending: false }, true).state).toBe("demo");
  });

  it("lets the real /me win when it answers", () => {
    expect(resolveSession({ error: unauthenticated, pending: false }, true)).toEqual({ state: "signed-out" });
    expect(resolveSession({ me: me({ roles: [] }), pending: false }, true).state).toBe("no-role");
    expect(resolveSession({ me: me({ roles: ["platform_admin"] }), pending: false }, true).state).toBe("admin");
  });
});
