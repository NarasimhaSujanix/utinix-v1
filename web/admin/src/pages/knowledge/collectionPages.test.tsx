import { ThemeProvider } from "@mui/material/styles";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/client";
import { collectionKeys, type CollectionDetail, type CollectionList, type CollectionRow, type CollectionWizard } from "../../api/live/collections";
import { makeTheme } from "../../theme";
import CollectionPage from "./CollectionPage";
import KnowledgeCollectionsPage from "./KnowledgeCollectionsPage";
import KnowledgeNewPage from "./KnowledgeNewPage";

/** Renders a page at `path` with the cache already holding the server's answers; nothing is fetched. */
async function render(page: ReactElement, route: string, path: string, data: [readonly unknown[], unknown][], errors: [readonly unknown[], Error][] = []) {
  // retryOnMount off: a query already in error renders its error instead of loading again.
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false, retryOnMount: false } } });
  for (const [key, value] of data) client.setQueryData(key, value);
  for (const [key, error] of errors) await expect(client.query({ queryKey: key, queryFn: () => Promise.reject(error) })).rejects.toBe(error);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ThemeProvider theme={makeTheme("light")}>
        <MemoryRouter initialEntries={[path]}>
          <Routes><Route path={route} element={page} /></Routes>
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

const row = (over: Partial<CollectionRow> = {}): CollectionRow => ({
  id: "c-1", name: "HR rules and circulars", department: "", ownerId: "u-1", owner: "Owner One", docs: 3, sensitivity: "Restricted",
  source: { kind: "upload", name: "Uploads" }, moreSources: 0, refresh: "Manual", lastSync: "", reading: false, ...over,
});

const wizard = (groups: CollectionWizard["groups"]): CollectionWizard => ({
  sourceTypes: [{ kind: "upload", label: "Upload files", description: "", connector: "" }], departments: [], owners: [], groups, fileTypes: [],
  sensitivities: ["Public", "Internal", "Restricted"], piiRules: [], profiles: [], effectiveFrom: [], schedules: [], sharepointSites: [],
  sharepointLibraries: [], driveFolders: [], eofficeCategories: [], sampleFiles: [],
});

const doc = (index: number, name: string, status: string, note = "") => ({ index, name, type: "PDF", path: "", version: "", status, effective: "", pages: 0, quality: 0, tables: 0, note, addedBy: "" });

const detail: CollectionDetail = {
  id: "c-1", name: "HR rules and circulars", department: "", ownerId: "u-1", owner: "Owner One", description: "Leave, transfers and allowances",
  sensitivity: "Restricted", access: "Groups", groups: ["HR-CO", "HR-Contract"], pii: "", ownerUploads: false, profile: "", versions: "", refresh: "Manual",
  stats: [], firstRead: null,
  sources: [{ index: 0, kind: "upload", label: "Uploads", path: "", schedule: "Manual", last: "", status: "", files: 4, permissions: "", signsInAs: "", credentials: "", changeDetection: "" }],
  documents: [doc(0, "Leave rules 2024.pdf", "Live"), doc(1, "Transfer policy.pdf", "Processing"), doc(2, "Old circular.pdf", "Quarantined", "encrypted"), doc(3, "HRA table.pdf", "Held")],
  syncs: [], usedBy: [], quality: { stats: [], bars: [], low: [], kinds: [], scripts: [] },
};

describe("Knowledge › Collections (AD-KN-01)", () => {
  it("lists the real collections, with their figures and a way to make a new one", async () => {
    const list: CollectionList = { items: [row(), row({ id: "c-2", name: "Tariff orders", sensitivity: "Internal", reading: true })], stats: [{ label: "Documents", value: "3", tone: "pri" }] };
    const html = await render(<KnowledgeCollectionsPage />, "/knowledge/collections", "/knowledge/collections", [[collectionKeys.list, list]]);
    expect(html).toContain("HR rules and circulars");
    expect(html).toContain("Tariff orders");
    expect(html).toContain("Restricted");
    expect(html).toContain("Reading");
    expect(html).toContain("Documents");
    expect(html).toContain('href="/knowledge/new"');
    // The connector steps the mockup showed are hidden, not mocked.
    expect(html).not.toContain("SharePoint");
  });

  it("shows an empty state that leads to creating the first collection", async () => {
    const html = await render(<KnowledgeCollectionsPage />, "/knowledge/collections", "/knowledge/collections", [[collectionKeys.list, { items: [], stats: [] }]]);
    expect(html).toContain("No collections yet");
    expect(html).toContain("Create the first collection");
  });

  it("says when the person may not see collections, instead of an empty list", async () => {
    const html = await render(<KnowledgeCollectionsPage />, "/knowledge/collections", "/knowledge/collections", [], [[collectionKeys.list, new ApiError(403, { code: "forbidden" })]]);
    expect(html).toContain("You do not have access to this");
    expect(html).not.toContain("No collections yet");
  });
});

describe("Knowledge › New collection (AD-KN-02)", () => {
  it("offers only what is built: name, description, sensitivity, groups with member counts, files", async () => {
    const html = await render(<KnowledgeNewPage />, "/knowledge/new", "/knowledge/new", [[collectionKeys.wizard, wizard([{ name: "HR-CO", members: 12 }, { name: "Board", members: 1 }])]]);
    expect(html).toContain("Name");
    expect(html).toContain("Sensitivity");
    expect(html).toContain("Who can find its documents");
    expect(html).toContain("HR-CO · 12 members");
    expect(html).toContain("Board · 1 member");
    expect(html).toContain("Choose files");
    expect(html).toContain("Create collection");
    for (const hidden of ["SharePoint", "Google Drive", "Reading profile", "Refresh", "Personal data"]) expect(html, hidden).not.toContain(hidden);
  });

  it("cannot create a collection nobody could find: no groups, no create", async () => {
    const html = await render(<KnowledgeNewPage />, "/knowledge/new", "/knowledge/new", [[collectionKeys.wizard, wizard([])]]);
    expect(html).toContain("no groups to choose from");
    const submit = /<button[^>]*type="submit"[^>]*>/.exec(html)?.[0] ?? "";
    expect(submit).toContain("disabled");
  });
});

describe("Knowledge › one collection (AD-KN-03, AD-KN-17)", () => {
  it("shows the details and who can find it on the overview", async () => {
    const html = await render(<CollectionPage />, "/collection/:id", "/collection/c-1", [[collectionKeys.detail("c-1"), detail]]);
    expect(html).toContain("HR rules and circulars");
    expect(html).toContain("Leave, transfers and allowances");
    expect(html).toContain("Restricted");
    expect(html).toContain("HR-CO");
    expect(html).toContain("HR-Contract");
    expect(html).toContain("Upload files");
    expect(html).toContain("Processing · 1");
  });

  it("lists the documents with their status, the failure in words and where to review", async () => {
    const html = await render(<CollectionPage />, "/collection/:id/documents", "/collection/c-1/documents", [[collectionKeys.detail("c-1"), detail]]);
    for (const name of ["Leave rules 2024.pdf", "Transfer policy.pdf", "Old circular.pdf", "HRA table.pdf"]) expect(html).toContain(name);
    for (const status of ["Live", "Processing", "Quarantined", "Held"]) expect(html).toContain(status);
    expect(html).toContain("File is password-protected");
    expect(html).toContain('href="/knowledge/quarantine"');
  });

  it("hides the tabs that have no real data yet", async () => {
    const html = await render(<CollectionPage />, "/collection/:id", "/collection/c-1", [[collectionKeys.detail("c-1"), detail]]);
    expect(html).toContain("Overview");
    expect(html).toContain('href="/collection/c-1/documents"');
    for (const tab of ["Sources", "Reading quality", "Sync history", "Settings", "Used by", "Sync now"]) expect(html, tab).not.toContain(tab);
  });
});
