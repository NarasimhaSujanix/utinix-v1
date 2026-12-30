import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/client";
import type { CollectionWizard } from "../../api/live/collections";
import { createErrorText, startDraft, toNewCollection, validateDraft } from "./collectionForm";

const wizard = (sensitivities: string[]) => ({ sensitivities, groups: [{ name: "HR-CO", members: 12 }] }) as unknown as CollectionWizard;

describe("new collection form (AD-KN-02)", () => {
  it("starts Internal when offered, with no group picked for the person", () => {
    expect(startDraft(wizard(["Public", "Internal", "Restricted"]))).toEqual({ name: "", description: "", sensitivity: "Internal", groups: [] });
    expect(startDraft(wizard(["Restricted"])).sensitivity).toBe("Restricted");
  });

  it("needs a name and at least one group", () => {
    expect(validateDraft({ name: "  ", description: "", sensitivity: "Internal", groups: [] })).toEqual({
      name: expect.any(String) as string,
      groups: expect.any(String) as string,
    });
    expect(validateDraft({ name: "HR rules", description: "", sensitivity: "Internal", groups: ["HR-CO"] })).toEqual({});
  });

  it("sends trimmed text and nothing about who is asking (I-2)", () => {
    const body = toNewCollection({ name: " HR rules ", description: " Leave ", sensitivity: "Restricted", groups: ["HR-CO", "HR-Contract"] });
    expect(body).toEqual({ name: "HR rules", description: "Leave", sensitivity: "Restricted", groups: ["HR-CO", "HR-Contract"] });
    expect(Object.keys(body).sort()).toEqual(["description", "groups", "name", "sensitivity"]);
  });

  it("explains the create problems a knowledge owner can act on", () => {
    expect(createErrorText(new ApiError(409, { code: "name_taken" }))).toMatch(/already exists/);
    expect(createErrorText(new ApiError(403, { code: "forbidden" }))).toMatch(/knowledge owners/);
    expect(createErrorText(new ApiError(400, { code: "unknown_group", detail: "No such group: HR-X" }))).toBe("No such group: HR-X");
  });
});
