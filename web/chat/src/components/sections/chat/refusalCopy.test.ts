import { describe, expect, test } from "vitest";
import { refusalCopy } from "./refusalCopy";

describe("refusalCopy", () => {
  test("not_found maps to polite copy without leaking the raw code", () => {
    const { title, hint } = refusalCopy("not_found");
    expect(title).not.toMatch(/not.?found/i);
    expect(hint).not.toMatch(/not.?found/i);
    expect(title.length).toBeGreaterThan(0);
    expect(hint.length).toBeGreaterThan(0);
  });

  test("not_permitted hints at access without exposing which source", () => {
    const { title, hint } = refusalCopy("not_permitted");
    expect(title).not.toMatch(/not.?permitted/i);
    expect(`${title} ${hint}`).toMatch(/access|admin|role/i);
  });

  test("out_of_scope gives a next step and hides the raw code", () => {
    const { title, hint } = refusalCopy("out_of_scope");
    expect(title).not.toMatch(/out.?of.?scope/i);
    expect(hint).not.toMatch(/out.?of.?scope/i);
    expect(hint.length).toBeGreaterThan(0);
  });

  test("undefined falls back to a safe generic message", () => {
    const { title, hint } = refusalCopy(undefined);
    expect(title).not.toMatch(/undefined|refused/i);
    expect(title.length).toBeGreaterThan(0);
    expect(hint.length).toBeGreaterThan(0);
  });
});
