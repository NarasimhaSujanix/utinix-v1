import { describe, expect, it } from "vitest";
import { rowKeyOpensFile } from "./ProjectKnowledge";

// No DOM test library in this package yet, so these check the row's keydown rule directly.
// A keydown on the Remove button bubbles to the row with target = button, currentTarget = row.
const row = {} as EventTarget;
const removeButton = {} as EventTarget;

describe("rowKeyOpensFile (#430)", () => {
  it("opens the file for Enter or Space on the focused row", () => {
    expect(rowKeyOpensFile({ key: "Enter", target: row, currentTarget: row })).toBe(true);
    expect(rowKeyOpensFile({ key: " ", target: row, currentTarget: row })).toBe(true);
  });

  it("leaves Enter and Space on the Remove button to the button, so its confirm dialog opens", () => {
    expect(rowKeyOpensFile({ key: "Enter", target: removeButton, currentTarget: row })).toBe(false);
    expect(rowKeyOpensFile({ key: " ", target: removeButton, currentTarget: row })).toBe(false);
  });

  it("ignores other keys on the row", () => {
    expect(rowKeyOpensFile({ key: "Tab", target: row, currentTarget: row })).toBe(false);
  });
});
