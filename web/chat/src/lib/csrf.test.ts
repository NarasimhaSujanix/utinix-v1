import { afterEach, describe, expect, it, vi } from "vitest";
import { csrfToken, needsCsrf } from "./csrf";

afterEach(() => { vi.unstubAllGlobals(); });

describe("csrf", () => {
  it("reads the __Host-utinix_csrf cookie only (#122)", () => {
    vi.stubGlobal("document", { cookie: "a=1; __Host-utinix_csrf=tok%3D1; other=2" });
    expect(csrfToken()).toBe("tok=1");
  });

  it("returns null when the cookie is absent", () => {
    vi.stubGlobal("document", { cookie: "a=1" });
    expect(csrfToken()).toBeNull();
  });

  it("requires the header for mutating methods only", () => {
    expect(needsCsrf("post")).toBe(true);
    expect(needsCsrf("PATCH")).toBe(true);
    expect(needsCsrf("delete")).toBe(true);
    expect(needsCsrf("get")).toBe(false);
    expect(needsCsrf(undefined)).toBe(false);
  });
});
