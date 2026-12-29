import { describe, expect, it } from "vitest";
import type { KnowledgeDocItem } from "services/api/knowledge";
import { effectiveText, toLookAt } from "./readQuality";

const doc = (extra: Partial<KnowledgeDocItem>): KnowledgeDocItem => ({ id: "d", name: "order.pdf", status: "live", ...extra });

describe("toLookAt", () => {
  it("says what is in doubt and on which pages, with runs shortened", () => {
    const concerns = [
      { page: 9, problem: "unsure" as const },
      { page: 3, problem: "unsure" as const },
      { page: 4, problem: "unsure" as const },
      { page: 5, problem: "unsure" as const },
      { page: 4, problem: "table_numbers" as const },
    ];
    expect(toLookAt(doc({ quality: 60, concerns }))).toBe("Hard to read: pages 3–5, 9. Table numbers uncertain: page 4.");
  });

  it("names no page for a file that has none", () => {
    expect(toLookAt(doc({ quality: 50, concerns: [{ problem: "picture_not_read" }] }))).toBe("Picture not read.");
  });

  it("asks nothing of a clean file, whatever its figure, or of one an owner has checked", () => {
    expect(toLookAt(doc({ quality: 90, concerns: [] }))).toBeUndefined();
    expect(toLookAt(doc({ quality: 0, checked: true, concerns: [{ page: 1, problem: "unsure" }] }))).toBeUndefined();
  });

  it("does not guess about a file without a reading", () => {
    expect(toLookAt(doc({}))).toBeUndefined();
  });

  it("keeps the mock data's own note", () => {
    expect(toLookAt(doc({ quality: 86, reason: "pp. 4, 9, 13 faded" }))).toBe("pp. 4, 9, 13 faded");
    expect(toLookAt(doc({ quality: 86 }))).toBe("Some pages hard to read");
    expect(toLookAt(doc({ quality: 40, status: "processing" }))).toBeUndefined();
  });
});

describe("effectiveText", () => {
  it("writes the server's time as an Indian calendar day", () => {
    // 1 April in India is still 31 March in UTC.
    expect(effectiveText("2026-03-31T18:30:00Z")).toBe("1 Apr 2026");
  });
  it("leaves the mock data's words alone, and a missing date empty", () => {
    expect(effectiveText("Today")).toBe("Today");
    expect(effectiveText(undefined)).toBe("");
  });
});
