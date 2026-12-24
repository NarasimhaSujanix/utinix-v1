import { describe, expect, it } from "vitest";
import { agentsTab } from "./AgentsPage";
import { readAssistantsSegment } from "./AssistantsPage";

// The side panel links to these URLs (#431); each must open its own tab or filter.
describe("agentsTab", () => {
  it("gives My agents, Ready-made and Runs their own URL", () => {
    expect(agentsTab("gallery")).toBe("gallery");
    expect(agentsTab("templates")).toBe("templates");
    expect(agentsTab("runs")).toBe("runs");
  });
  it("falls back to My agents for anything else", () => {
    expect(agentsTab(undefined)).toBe("gallery");
    expect(agentsTab("mine")).toBe("gallery");
  });
});

describe("readAssistantsSegment", () => {
  it("reads Owned by me and Made by me as tabs", () => {
    expect(readAssistantsSegment("owned")).toEqual({ tab: "owned", dept: "" });
    expect(readAssistantsSegment("mine")).toEqual({ tab: "mine", dept: "" });
  });
  it("reads any other segment as a department filter on All", () => {
    expect(readAssistantsSegment("Human Resources")).toEqual({ tab: "all", dept: "Human Resources" });
    expect(readAssistantsSegment(undefined)).toEqual({ tab: "all", dept: "" });
  });
});
