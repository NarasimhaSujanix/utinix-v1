import { describe, expect, it, vi } from "vitest";
import { addEach, knowledgeFileError } from "./knowledgeFiles";

describe("knowledgeFileError", () => {
  it("never talks about a chat or attaching", () => {
    for (const code of ["encrypted", "too_large", "too_many_pages", "unsupported_type", "type_mismatch", "archive_not_supported", "corrupt", "new_code"]) {
      expect(knowledgeFileError(code)).not.toMatch(/chat|attach/i);
    }
    expect(knowledgeFileError("encrypted")).toBe("This file is password-protected. Remove the password, then add it again.");
  });

  it("says what a refused request means", () => {
    expect(knowledgeFileError("forbidden")).toMatch(/knowledge owner/);
    expect(knowledgeFileError("storage_unavailable")).toMatch(/Try again/);
  });
});

describe("addEach", () => {
  const file = (name: string): File => new File(["x"], name);

  it("adds the others when one is refused, and says which and why", async () => {
    const add = vi.fn((f: File) => (f.name === "b.pdf" ? Promise.reject(Object.assign(new Error("refused"), { code: "encrypted" })) : Promise.resolve()));
    const result = await addEach([file("a.pdf"), file("b.pdf"), file("c.pdf")], add);
    expect(add).toHaveBeenCalledTimes(3);
    expect(result.added).toBe(2);
    expect(result.refused).toEqual(["b.pdf: This file is password-protected. Remove the password, then add it again."]);
  });
});
