import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { KnowledgeDocItem } from "services/api/knowledge";

const docs: KnowledgeDocItem[] = [
  { id: "a", name: "Schedule of charges 2019.pdf", status: "live", quality: 86, reason: "pp. 4, 9, 13 faded" },
  { id: "b", name: "Tariff Order 2026-27.pdf", status: "live", quality: 99 },
];

// The mock API has no count of unaccepted places: there a low score says a document needs a look.
const render = async (): Promise<string> => {
  vi.resetModules();
  vi.stubEnv("VITE_FEATURE_MOCK", "1");
  vi.stubEnv("VITE_REAL_CHAT", "0");
  const { default: KnowledgeQuality } = await import("./KnowledgeQuality");
  return renderToStaticMarkup(
    <KnowledgeQuality pagesCleanPct={97.8} tablesPct={94} docs={docs} canEdit onReplace={() => undefined} />,
  );
};

afterEach(() => { vi.unstubAllEnvs(); });

describe("KnowledgeQuality on the mock API", () => {
  it("still lists a document with a low score and its note", async () => {
    const html = await render();
    expect(html).toContain("Schedule of charges 2019.pdf");
    expect(html).toContain("pp. 4, 9, 13 faded");
    expect(html).not.toContain("Tariff Order 2026-27.pdf");
    expect(html).toContain("Upload a better scan");
    expect(html).toMatch(/>97\.8%</);
  });
});
