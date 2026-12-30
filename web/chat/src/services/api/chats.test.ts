import { describe, expect, it } from "vitest";
import { messageBody } from "./chats";

describe("messageBody (#580, ADR 0030)", () => {
  it("sends the picked model, so a Claude pick is answered by Claude", () => {
    expect(messageBody({ text: "Late payment surcharge?", modelId: "claude" })).toEqual({
      content: "Late payment surcharge?",
      modelId: "claude",
    });
  });

  it("sends nothing the contract would reject (NewMessage has additionalProperties: false)", () => {
    const body = messageBody({ text: "Hi", modelId: "reason", research: true, connectors: ["sap"], styleId: "x" });
    expect(Object.keys(body).sort()).toEqual(["content", "modelId"]);
  });

  it("leaves modelId out when none is picked, so the server answers with its own model", () => {
    expect(messageBody({ text: "Hi", modelId: "" })).toEqual({ content: "Hi" });
  });
});
