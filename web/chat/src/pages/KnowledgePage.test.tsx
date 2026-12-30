import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { SWRConfig } from "swr";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { KnowledgeItem } from "services/api/knowledge";

const collection = (over: Partial<KnowledgeItem> = {}): KnowledgeItem => ({
  id: "0192f000-0000-7000-8000-000000000001",
  name: "Tariff orders",
  sensitivity: "internal",
  noAccess: false,
  count: 3,
  updatedAt: "2026-12-29T10:00:00Z",
  role: "reader",
  sources: [],
  usedBy: [],
  reviewCount: 0,
  canReview: false,
  mySuggestions: [],
  ...over,
});

// The page as the real backend serves it (VITE_REAL_CHAT=1), or as the mock API does.
const render = async (items: KnowledgeItem[], env: { real: boolean } = { real: true }): Promise<string> => {
  vi.resetModules();
  vi.stubEnv("VITE_FEATURE_MOCK", "1");
  vi.stubEnv("VITE_REAL_CHAT", env.real ? "1" : "0");
  const { default: KnowledgePage } = await import("./KnowledgePage");
  return renderToStaticMarkup(
    <MemoryRouter initialEntries={["/knowledge"]}>
      <SWRConfig value={{ provider: () => new Map(), fallback: { "/knowledge": { items } } }}>
        <KnowledgePage />
      </SWRConfig>
    </MemoryRouter>,
  );
};

const text = (html: string): string => html.replace(/&#x27;|&#39;/g, "'");

afterEach(() => { vi.unstubAllEnvs(); });

describe("KnowledgePage on the real backend", () => {
  it("says so when the caller can read no collection", async () => {
    const html = text(await render([]));
    expect(html).toContain("You don't have access to any knowledge collections yet");
    expect(html).not.toContain("Other collections I can read");
  });

  it("lists the readable collections with their counts and owner", async () => {
    const html = text(
      await render([
        collection(),
        collection({ id: "0192f000-0000-7000-8000-000000000002", name: "Mine", role: "owner", owner: { id: "u", name: "Asha Rao" } }),
      ]),
    );
    expect(html).toContain("Tariff orders");
    expect(html).toContain("3 documents");
    expect(html).toContain("Other collections I can read");
    expect(html).toContain("Collections I look after");
    expect(html).toContain("owner Asha Rao");
    expect(html).not.toContain("undefined");
    expect(html).not.toContain("You don't have access");
  });

  it("counts the files waiting for someone who may decide on them", async () => {
    const html = text(await render([collection({ canReview: true, reviewCount: 2 })]));
    expect(html).toContain("Waiting for my review (2)");
    expect(html).toContain("2 waiting for review");
  });

  it("hides what has no server yet, and the review from those who may not decide", async () => {
    const html = text(await render([collection()]));
    expect(html).not.toContain("New collection");
    expect(html).not.toContain("Waiting for my review");
    expect(html).not.toContain("1 - Add");
  });
});

describe("KnowledgePage on the mock API", () => {
  it("keeps the full demo: new collection and the review tab", async () => {
    const html = text(await render([collection()], { real: false }));
    expect(html).toContain("New collection");
    expect(html).toContain("Waiting for my review");
  });
});
