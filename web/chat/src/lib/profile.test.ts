import { describe, expect, it } from "vitest";
import { profilePatch } from "./profile";

describe("profilePatch", () => {
  it("never sends the department (I-2: it comes from the directory)", () => {
    const patch = profilePatch({ nickname: "Asha", dept: "Typed by the user", lang: "en-IN", context: "Billing" });
    expect(patch).toEqual({ nickname: "Asha", lang: "en-IN", context: "Billing" });
    expect("dept" in patch).toBe(false);
  });
});
