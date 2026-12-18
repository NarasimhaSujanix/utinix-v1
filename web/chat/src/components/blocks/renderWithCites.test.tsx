import { Fragment } from "react";
import { describe, expect, it } from "vitest";
import CiteButton from "./CiteButton";
import { PLAIN_REF, renderWithCites } from "./renderWithCites";

const ctx = { messageId: "m1", citationsById: { 1: "m1#1", 2: "m1#2" } };
const kinds = (parts: JSX.Element[]): string[] => parts.map((p) => (p.type === CiteButton ? "cite" : p.type === Fragment ? "text" : "other"));

describe("renderWithCites", () => {
  it("turns an answer's [N] markers into cite buttons", () => {
    const parts = renderWithCites("Full pay [1], [2].", ctx, PLAIN_REF);
    expect(kinds(parts)).toEqual(["text", "cite", "text", "cite", "text"]);
    expect((parts[1]?.props as { refN: number }).refN).toBe(1);
  });

  it("leaves a [N] with no source as plain text", () => {
    const parts = renderWithCites("See clause [7] of the order.", ctx, PLAIN_REF);
    expect(kinds(parts)).toEqual(["text"]);
  });

  it("still reads the [cite ref=N] token of blocks", () => {
    expect(kinds(renderWithCites("Rule [cite ref=2] applies.", ctx))).toEqual(["text", "cite", "text"]);
  });
});
