import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router";
import { SnackbarProvider } from "notistack";
import { SWRConfig } from "swr";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { KnowledgeDocItem, KnowledgeItem } from "services/api/knowledge";

vi.mock("providers/AuthProvider", () => ({ useAuth: () => ({ user: { id: "u1", name: "Priya Sen" } }) }));

const ID = "0192f000-0000-7000-8000-000000000001";

const doc = (name: string, over: Partial<KnowledgeDocItem> = {}): KnowledgeDocItem => ({
  id: name,
  name,
  status: "live",
  effectiveAt: "2026-12-01T00:00:00Z",
  updatedAt: "2026-12-02T00:00:00Z",
  pages: 12,
  ...over,
});

const collection = (over: Partial<KnowledgeItem> = {}): KnowledgeItem => ({
  id: ID,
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
  quality: [85, 50],
  docs: [
    doc("Clean order.pdf", { quality: 100 }),
    doc("Faded schedule.pdf", { quality: 62, toCheck: 3 }),
    doc("Accepted scan.pdf", { quality: 80 }),
    doc("Old circular.pdf"),
  ],
  review: [],
  ...over,
});

// The page as the real backend serves it (VITE_REAL_CHAT=1): what a reader of the collection sees.
// With `real` false it is the mock build, where documents are added and replaced straight away.
const render = async (tab: string, k: KnowledgeItem, real = true): Promise<string> => {
  vi.resetModules();
  vi.stubEnv("VITE_FEATURE_MOCK", "1");
  vi.stubEnv("VITE_REAL_CHAT", real ? "1" : "0");
  const { default: KnowledgeDetailPage } = await import("./KnowledgeDetailPage");
  return renderToStaticMarkup(
    <MemoryRouter initialEntries={[`/knowledge/${ID}${tab}`]}>
      <SWRConfig value={{ provider: () => new Map(), fallback: { [`/knowledge/${ID}`]: k } }}>
        <SnackbarProvider>
          <Routes>
            <Route path="knowledge/:id/*" element={<KnowledgeDetailPage />} />
          </Routes>
        </SnackbarProvider>
      </SWRConfig>
    </MemoryRouter>,
  );
};

/** The text of one document's table row: no tags, and none of the CSS emotion writes inline. */
const row = (html: string, name: string): string => {
  const rows = html.replace(/<style[^>]*>[\s\S]*?<\/style>/g, "").split("<tr");
  const found = rows.find((r) => r.includes(name));
  if (found === undefined) throw new Error(`no row for ${name}`);
  return found.replace(/^[^>]*>/, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
};

afterEach(() => { vi.unstubAllEnvs(); });

describe("Read Quality on the real backend", () => {
  it("shows each document's score in the documents list", async () => {
    const html = await render("/documents", collection());
    expect(html).toContain("Reading quality");
    expect(row(html, "Clean order.pdf")).toContain("100%");
    expect(row(html, "Faded schedule.pdf")).toContain("62%");
    expect(row(html, "Old circular.pdf")).not.toContain("%");
  });

  it("marks a document whose unclear places nobody has accepted", async () => {
    const html = await render("/documents", collection());
    expect(row(html, "Faded schedule.pdf")).toContain("Live - some pages unclear");
    expect(row(html, "Accepted scan.pdf")).not.toContain("unclear");
    expect(row(html, "Clean order.pdf")).not.toContain("unclear");
  });

  it("shows a score of zero as zero, not as unknown", async () => {
    const html = await render("/documents", collection({ docs: [doc("Unreadable.pdf", { quality: 0, toCheck: 9 })] }));
    expect(row(html, "Unreadable.pdf")).toContain("0%");
  });

  it("opens the Reading quality tab with the collection's totals", async () => {
    const html = await render("/quality", collection());
    expect(html).toContain("Pages read cleanly");
    expect(html).toMatch(/>85%</);
    expect(html).toMatch(/>50%</);
    expect(html).toContain("Documents to look at");
  });

  it("lists only the documents with places nobody has accepted", async () => {
    const html = await render("/quality", collection());
    expect(row(html, "Faded schedule.pdf")).toContain("3 places were hard to read");
    expect(html).not.toContain("Accepted scan.pdf");
    expect(html).not.toContain("Clean order.pdf");
  });

  it("says one place in the singular", async () => {
    const html = await render("/quality", collection({ docs: [doc("One page.pdf", { quality: 90, toCheck: 1 })] }));
    expect(row(html, "One page.pdf")).toContain("1 place was hard to read");
  });

  it("gives no table share when the documents have no table", async () => {
    const html = await render("/quality", collection({ quality: [100] }));
    expect(html).toMatch(/>100%</);
    expect(html).not.toMatch(/>0%</);
  });

  it("gives no share at all when no document has a reading", async () => {
    const html = await render("/quality", collection({ quality: [], docs: [doc("Old circular.pdf")] }));
    expect(html).toContain("Pages read cleanly");
    expect(html).not.toMatch(/>\d+%</);
    expect(html).toContain("No reading is known for these documents yet.");
    expect(html).not.toMatch(/>0</); // not "0 documents to look at": nothing was measured
  });

  it("does not tell a reader to replace scans, and has no empty actions column", async () => {
    const html = await render("/quality", collection());
    expect(html).not.toContain("replace poor scans");
    const noneToCheck = await render("/quality", collection({ docs: [doc("Clean order.pdf", { quality: 100 })] }));
    expect(noneToCheck).not.toContain("Actions");
  });

  it("says so when the figures cover only the documents listed", async () => {
    const html = await render("/quality", collection({ count: 1501 }));
    expect(html).toContain("These figures cover the newest 4 of 1501 documents.");
    expect(await render("/quality", collection({ count: 4 }))).not.toContain("These figures cover");
  });
});

// Nobody publishes into a collection alone (ADR 0042): a better scan is sent in for the owners.
describe("A better scan from Reading quality", () => {
  const SCAN = "Upload a better scan";

  it("offers it on a document that needs a look, to anyone who may send a file in", async () => {
    const html = await render("/quality", collection());
    expect(row(html, "Faded schedule.pdf")).toContain(SCAN);
    expect(html).toContain('aria-label="Upload a better scan of Faded schedule.pdf"');
    expect(html).toContain("send the owners a better scan");
    expect(html).toContain("Actions");
  });

  it("offers it to an owner too: another owner approves", async () => {
    expect(row(await render("/quality", collection({ role: "owner" })), "Faded schedule.pdf")).toContain(SCAN);
  });

  it("offers nothing to someone who cannot open the collection", async () => {
    const html = await render("/quality", collection({ role: "none", noAccess: true }));
    expect(html).toContain("is restricted");
    expect(html).not.toContain(SCAN);
  });

  it("leaves the mock build as it was: a reader there gets no action", async () => {
    const html = await render("/quality", collection(), false);
    expect(row(html, "Faded schedule.pdf")).toContain("3 places were hard to read");
    expect(html).not.toContain(SCAN);
    expect(html).not.toContain("Actions");
    expect(html).not.toContain("send the owners");
  });

  it("offers nothing on a document with no concerns", async () => {
    const html = await render("/quality", collection());
    expect(html.split(`${SCAN} of `)).toHaveLength(2); // one document to look at, one action
    for (const fine of ["Clean order.pdf", "Accepted scan.pdf", "Old circular.pdf"]) expect(html).not.toContain(fine);
    const allFine = await render("/quality", collection({ docs: [doc("Clean order.pdf", { quality: 100, toCheck: 0 })] }));
    expect(allFine).not.toContain(SCAN);
    expect(allFine).not.toContain("send the owners");
  });
});
