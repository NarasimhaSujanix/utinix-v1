import type { ReactElement, ReactNode } from "react";
import { isValidElement } from "react";
import { describe, expect, it } from "vitest";
import CiteButton from "./CiteButton";
import Inline from "./Inline";

const ctx = { messageId: "m1", citationsById: { 1: "m1#1", 2: "m1#2" } };

// Pull a flat list of the leaf tag/type names from a React tree, so we can assert the
// structure (bold with a nested cite button, code with a literal cite token) without a DOM.
const flatten = (node: ReactNode): string[] => {
  if (node === null || node === undefined || typeof node === "boolean") return [];
  if (typeof node === "string" || typeof node === "number") return [`"${String(node)}"`];
  if (Array.isArray(node)) return node.flatMap(flatten);
  if (isValidElement(node)) {
    const el = node as ReactElement<{ children?: ReactNode }>;
    const t = el.type;
    const name = typeof t === "string" ? t : (t === CiteButton ? "cite" : (t as { displayName?: string; name?: string }).displayName ?? (t as { name?: string }).name ?? "elem");
    const inner = flatten(el.props.children);
    return inner.length > 0 ? [`<${name}>`, ...inner, `</${name}>`] : [`<${name}/>`];
  }
  return [];
};

const invokeInline = (text: string): ReactNode => {
  const el = Inline({ text, ctx }) as ReactElement<{ children?: ReactNode }>;
  return el.props.children ?? null;
};

describe("Inline", () => {
  it("renders plain [cite ref=N] outside bold as a cite button", () => {
    const seq = flatten(invokeInline("Rule [cite ref=1] applies."));
    expect(seq).toContain("<cite/>");
    expect(seq.join("")).not.toContain("[cite ref=1]");
  });

  // Lourdu's bug on closed #215: a [cite ref=N] inside **bold** rendered as the literal
  // token, because the bold slice was passed through as plain text without re-tokenisation.
  it("renders [cite ref=N] nested inside **bold** as a cite button, not literal text", () => {
    const seq = flatten(invokeInline("**Section 5.5 [cite ref=1] applies here**."));
    expect(seq).toContain("<b>");
    const b = seq.indexOf("<b>");
    const close = seq.indexOf("</b>");
    expect(close).toBeGreaterThan(b);
    expect(seq.slice(b, close)).toContain("<cite/>"); // the cite is nested inside bold
    expect(seq.join("")).not.toContain("[cite ref=1]");
  });

  it("keeps [cite ref=N] inside `code` as literal text (code is verbatim)", () => {
    const seq = flatten(invokeInline("See `cfg[cite ref=1]` for the flag."));
    expect(seq).toContain("<code>");
    const c = seq.indexOf("<code>");
    const close = seq.indexOf("</code>");
    expect(close).toBeGreaterThan(c);
    expect(seq.slice(c, close).join("")).toContain("[cite ref=1]");
    expect(seq.slice(c, close)).not.toContain("<cite/>");
  });
});
