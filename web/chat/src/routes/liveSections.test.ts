import { describe, expect, it } from "vitest";
import { railItems } from "./sitemap";

describe("railItems on the real backend", () => {
  it("shows only the sections whose API exists (DNR-06)", () => {
    expect(railItems.map((i) => i.key)).toEqual(["new", "chats", "knowledge"]);
  });
});
