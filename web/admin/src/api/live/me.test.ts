import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, setTransport } from "../client";
import { getMe, signOut } from "./me";

const seen: Request[] = [];

function answer(status: number, body: unknown) {
  setTransport((request) => {
    seen.push(request);
    return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
  });
}

beforeEach(() => {
  seen.length = 0;
  vi.stubGlobal("window", { location: { origin: "http://console.test" } });
  vi.stubGlobal("document", { cookie: "__Host-utinix_csrf=csrf-test" });
});

afterEach(() => {
  vi.unstubAllGlobals();
  setTransport((request) => fetch(request));
});

describe("me live client", () => {
  it("reads /api/v1/me with a plain GET", async () => {
    answer(200, { user: { id: "u-1", name: "Asha" }, workspaces: [] });
    expect((await getMe()).user.name).toBe("Asha");
    expect(seen[0]?.method).toBe("GET");
    expect(new URL(seen[0]?.url ?? "").pathname).toBe("/api/v1/me");
  });

  it("turns no session into a 401 ApiError with the API's code", async () => {
    answer(401, { type: "about:blank", title: "Sign in first", status: 401, code: "unauthenticated" });
    const err = await getMe().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(401);
    expect((err as ApiError).code).toBe("unauthenticated");
  });

  it("signs out with a POST to /auth/logout carrying the CSRF token, and returns the provider's logout URL", async () => {
    answer(200, { logout_url: "https://idp.test/logout" });
    expect(await signOut()).toEqual({ logout_url: "https://idp.test/logout" });
    expect(seen[0]?.method).toBe("POST");
    expect(new URL(seen[0]?.url ?? "").pathname).toBe("/auth/logout");
    expect(seen[0]?.headers.get("X-CSRF-Token")).toBe("csrf-test");
  });
});
