import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { chatFileError } from "./chatFileErrors";

const contract = readFileSync(new URL("../../../../contracts/openapi/chat.yaml", import.meta.url), "utf8");
const chatFile = /^ {4}ChatFile:\r?\n(?:(?: {5,}.*)?\r?\n)*/m.exec(contract)?.[0] ?? "";
const codes = [...chatFile.matchAll(/^ {12}- (\w+)\r?$/gm)]
  .map(([, code]) => code ?? "")
  .filter((code) => code !== "null");

describe("chatFileError", () => {
  it("has its own message for every code in the contract", () => {
    expect(codes).toContain("encrypted");
    expect(codes).toContain("blocked_by_scan");
    const general = chatFileError("a_code_from_a_newer_server");
    expect(codes.filter((code) => chatFileError(code) === general)).toEqual([]);
  });

  it("never leaves an unknown code blank", () => {
    expect(chatFileError("toString")).toBe("This file could not be read.");
  });
});
