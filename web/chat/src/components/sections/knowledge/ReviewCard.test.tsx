import { renderToStaticMarkup } from "react-dom/server";
import { SnackbarProvider } from "notistack";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { KnowledgeDocItem } from "services/api/knowledge";

const sent: KnowledgeDocItem = {
  id: "0192f000-0000-7000-8000-000000000009",
  name: "deposit.pdf",
  type: "PDF",
  by: { id: "u", name: "Chand Das" },
  status: "review",
  updatedAt: "2026-12-30T06:00:00Z",
  reason: "Asked for every week",
  replaces: true,
};

const render = async (doc: KnowledgeDocItem, real: boolean): Promise<string> => {
  vi.resetModules();
  vi.stubEnv("VITE_FEATURE_MOCK", "1");
  vi.stubEnv("VITE_REAL_CHAT", real ? "1" : "0");
  const { default: ReviewCard } = await import("./ReviewCard");
  return renderToStaticMarkup(
    <SnackbarProvider>
      <ReviewCard doc={doc} onDecide={() => undefined} onOpen={() => Promise.resolve()} />
    </SnackbarProvider>,
  );
};

afterEach(() => { vi.unstubAllEnvs(); });

describe("ReviewCard", () => {
  it("shows who sent a file and why, and claims nothing about a file nobody has read", async () => {
    const html = await render(sent, true);
    expect(html).toContain("Suggested by Chand Das on 30 Dec 2026 - Asked for every week");
    expect(html).toContain("not read yet");
    expect(html).toContain("same name as another file");
    expect(html).toContain("Download");
    for (const claim of ["pages", "read cleanly", "no personal data", "effective"]) {
      expect(html).not.toContain(claim);
    }
  });
});
