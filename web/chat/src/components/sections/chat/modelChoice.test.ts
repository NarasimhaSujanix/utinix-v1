import { describe, expect, it } from "vitest";
import type { Model } from "services/api/types";
import { currentModel, modelCaption, modelName, offeredModels, ownModel } from "./modelChoice";

const claude: Model = {
  id: "claude",
  name: "Claude Haiku (Anthropic)",
  desc: "Interim",
  contextLen: 32_768,
  enabled: true,
  external: true,
};

describe("model choice (ADR 0030)", () => {
  it("offers only our own model until the server answers", () => {
    expect(offeredModels(undefined)).toEqual([ownModel]);
    expect(offeredModels([])).toEqual([ownModel]);
  });

  it("offers what the server lists, enabled ones only", () => {
    expect(offeredModels([ownModel, claude]).map((m) => m.id)).toEqual(["reason", "claude"]);
    expect(offeredModels([ownModel, { ...claude, enabled: false }]).map((m) => m.id)).toEqual([
      "reason",
    ]);
  });

  it("falls back to the first offered model when the picked one is gone", () => {
    expect(currentModel([ownModel, claude], "claude").id).toBe("claude");
    expect(currentModel([ownModel], "claude").id).toBe("reason");
  });

  it("says an outside model sends the question outside the network", () => {
    expect(modelCaption(claude)).toMatch(/outside your network/);
    expect(modelCaption(ownModel)).not.toMatch(/outside/);
  });

  it("can leave our own model out of a demo's menu, but never leaves the menu empty", () => {
    expect(offeredModels([ownModel, claude], true)).toEqual([claude]);
    expect(offeredModels([ownModel], true)).toEqual([ownModel]);
    expect(offeredModels(undefined, true)).toEqual([ownModel]);
  });
});

describe("modelName (#580)", () => {
  it("names an answer by its model, not its alias", () => {
    expect(modelName([ownModel, claude], "claude")).toBe("Claude Haiku (Anthropic)");
    expect(modelName([ownModel], "reason")).toBe("Utinix Reason");
  });

  it("shows the alias when the menu does not have it (Claude switched off since)", () => {
    expect(modelName([ownModel], "claude")).toBe("claude");
  });
});
