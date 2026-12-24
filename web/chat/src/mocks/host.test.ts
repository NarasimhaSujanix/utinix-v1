import { describe, expect, it } from "vitest";
import { assertMockHostAllowed, isLocalHost } from "./host";

describe("mock host guard (#156)", () => {
  it.each(["localhost", "127.0.0.1", "[::1]", "::1", "chat.localhost", "LOCALHOST"])("allows %s", (h) => {
    expect(isLocalHost(h)).toBe(true);
    expect(() => { assertMockHostAllowed(h, false); }).not.toThrow();
  });

  it.each(["main.d2q6j0fvd0bjnl.amplifyapp.com", "192.168.0.127", "localhost.example.com"])(
    "refuses %s without the public-demo opt-in",
    (h) => {
      expect(isLocalHost(h)).toBe(false);
      expect(() => { assertMockHostAllowed(h, false); }).toThrow(/mock API was not started/);
    },
  );

  it("allows a non-local host when the build opts in to a public demo", () => {
    expect(() => { assertMockHostAllowed("main.d2q6j0fvd0bjnl.amplifyapp.com", true); }).not.toThrow();
  });
});
