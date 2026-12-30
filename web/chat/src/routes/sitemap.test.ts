import { describe, expect, it } from "vitest";
import {
  allRailItems,
  previewed,
  sectionForPathname,
  visibleRail,
  type SitemapItem,
} from "./sitemap";

const item = (key: SitemapItem["key"]): SitemapItem => ({
  key,
  label: key,
  icon: "x",
  path: `/${key}`,
  group: "pin",
});
const all = (["new", "chats", "projects", "artifacts", "agents"] as const).map(item);
const keys = (items: SitemapItem[]): string[] => items.map((i) => i.key);
const real = (sections: "all" | string[]) => ({
  mock: false,
  sections: sections === "all" ? ("all" as const) : new Set(sections),
});

// DNR-06: out-of-phase sections stay hidden on the real backend unless switched on (ADR 0029).
describe("visibleRail", () => {
  it("shows only chat on the real backend with no flag", () => {
    expect(keys(visibleRail(all, real([])))).toEqual(["new", "chats"]);
  });
  it("adds only the sections the flag names", () => {
    expect(keys(visibleRail(all, real(["artifacts"])))).toEqual(["new", "chats", "artifacts"]);
  });
  it("keeps Files hidden until VITE_FEATURE_SECTIONS names it", () => {
    expect(keys(visibleRail(allRailItems, real([])))).not.toContain("files");
    expect(keys(visibleRail(allRailItems, real(["files"])))).toContain("files");
    expect(sectionForPathname("/files")).toBe("files");
  });
  it("shows every section with all, and in a mock build", () => {
    expect(keys(visibleRail(all, real("all")))).toEqual(keys(all));
    expect(keys(visibleRail(all, { mock: true, sections: new Set<string>() }))).toEqual(keys(all));
  });
});

describe("previewed", () => {
  it("never opens gated pages for a P0 section key named in the flag", () => {
    // A future gated page under a P0 section (the chats regex already reserves /usecases)
    // must not open just because someone writes VITE_FEATURE_SECTIONS=chats.
    expect(previewed("chats", real(["chats"]))).toBe(false);
    expect(previewed("chats", real("all"))).toBe(true);
  });
});

// PhaseGate finds a page's section with sectionForPathname: a rail item without a matching
// pattern would redirect home even with its flag on (review on #548).
describe("sectionForPathname", () => {
  it("resolves every rail section's own path to itself", () => {
    for (const item of allRailItems) expect(sectionForPathname(item.path)).toBe(item.key);
  });
});
