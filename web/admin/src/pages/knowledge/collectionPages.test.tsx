import { ThemeProvider } from "@mui/material/styles";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/client";
import { collectionKeys, type CollectionDetail, type CollectionList, type CollectionRow, type CollectionWizard } from "../../api/live/collections";
import { readQualityKeys, type ReadQualityCollection, type ReadQualityDocument, type Reading } from "../../api/live/readQuality";
import { makeTheme } from "../../theme";
import CollectionPage from "./CollectionPage";
import KnowledgeCollectionsPage from "./KnowledgeCollectionsPage";
import KnowledgeNewPage from "./KnowledgeNewPage";
import { startDraft, type ChosenFile, type CollectionDraft, type DraftErrors } from "./collectionForm";
import { addFiles, type FileUpload } from "./collectionParts";
import { AccessStep, BasicsStep, IncludeStep, ReadingStep, ReviewStep, SourcesStep, Stepper } from "./wizardSteps";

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

const tile = (kind: CollectionWizard["sourceTypes"][number]["kind"], label: string, available = false) => ({
  kind, label, description: `${label} description`, connector: available ? "" : "Not connected", available,
});

const wizard = (groups: CollectionWizard["groups"]): CollectionWizard => ({
  sourceTypes: [
    tile("upload", "Upload files", true), tile("sharepoint", "SharePoint"), tile("gdrive", "Google Drive"), tile("share", "Windows share"),
    tile("eoffice", "NIC e-Office"), tile("web", "Web pages"),
  ],
  departments: ["Commercial"], departmentOptions: [{ id: "d-1", name: "Commercial" }],
  owners: [{ id: "u-1", name: "Owner One", department: "Commercial" }], groups, fileTypes: ["PDF", "Word"],
  fileTypeOptions: [{ label: "PDF", extensions: ["pdf"] }, { label: "Word", extensions: ["docx"] }], maxFileMb: 200,
  sensitivities: ["Public", "Internal", "Restricted"], piiRules: ["Mask and publish", "Hold for the owner's review"], profiles: ["Knowledge"],
  effectiveFrom: ["The document's own date, else when it is read", "Upload date", "I set it per file"], schedules: [], sharepointSites: [],
  sharepointLibraries: [], driveFolders: [], eofficeCategories: [], sampleFiles: [],
});

const W = wizard([{ name: "HR-CO", members: 12 }, { name: "Board", members: 1 }]);
const draft = (over: Partial<CollectionDraft> = {}): CollectionDraft => ({ ...startDraft(W), name: "HR rules", groups: ["HR-CO"], ...over });
const noop = () => undefined;
const none: DraftErrors = {};
const chosen = (name: string, bytes = 2048, date = ""): ChosenFile => ({ key: name, file: new File([new Uint8Array(bytes)], name), date });

/** Static markup of one step, in the theme; steps take everything as props. */
const step = (el: ReactElement) => renderToStaticMarkup(<ThemeProvider theme={makeTheme("light")}>{el}</ThemeProvider>);

/** The opening tag of the button whose accessible name starts with `label`. */
const buttonTag = (html: string, label: string) => new RegExp(`<button[^>]*aria-label="${label}[^"]*"[^>]*>`).exec(html)?.[0] ?? "";

const doc = (index: number, name: string, status: string, note = "") => ({ index, name, type: "PDF", path: "", version: "", status, effective: "", pages: 0, quality: 0, tables: 0, note, addedBy: "" });

const detail: CollectionDetail = {
  id: "c-1", name: "HR rules and circulars", department: "", ownerId: "u-1", owner: "Owner One", description: "Leave, transfers and allowances",
  sensitivity: "Restricted", access: "Groups", groups: ["HR-CO", "HR-Contract"], departmentId: "d-1",
  includes: { fileTypes: ["PDF", "Word"], exclude: "*draft*, ~$*", maxFileMb: 50, duplicates: "Keep one copy" },
  pii: "Hold for the owner's review", ownerUploads: false, profile: "Knowledge", effectiveFrom: "Upload date",
  versions: "The version with the later effective date is in force.", refresh: "Uploads don't need a refresh",
  stats: [], firstRead: null,
  sources: [{ index: 0, kind: "upload", label: "Uploads", path: "", schedule: "Manual", last: "", status: "", files: 4, permissions: "", signsInAs: "", credentials: "", changeDetection: "" }],
  documents: [doc(0, "Leave rules 2024.pdf", "Live"), doc(1, "Transfer policy.pdf", "Processing"), doc(2, "Old circular.pdf", "Quarantined", "encrypted"), doc(3, "HRA table.pdf", "Held")],
  syncs: [], usedBy: [], quality: { stats: [], bars: [], low: [], kinds: [], scripts: [] },
};

const figures = (over: Partial<ReadQualityCollection> = {}): ReadQualityCollection => ({
  collection_id: "c-1", name: "HR rules and circulars", documents: 4, quality: 91, parts: 58, clean: 53, tables: 6, tables_clean: 5, to_check: 2, ...over,
});

const reading = (jobId: string, fileName: string, over: Partial<Reading>): ReadQualityDocument => ({
  job: { job_id: jobId, collection_id: "c-1", state: "succeeded", chunk_count: 12, failures: [] }, file_name: fileName, version_no: 1, in_force: true,
  reading: { job_id: jobId, kind: "scanned", pages: 14, quality: 100, parts: 14, clean: 14, tables: 0, tables_clean: 0, scripts: ["latin"], concerns: [], ...over },
});

/** What the two Read Quality routes answer: every collection's figures, and the documents of c-1. */
const readQuality: [readonly unknown[], unknown][] = [
  [readQualityKeys.collections, { items: [figures(), figures({ collection_id: "c-2", name: "Tariff orders", quality: 77, parts: 120, clean: 93, tables: 31, tables_clean: 30, to_check: 7 })] }],
  [readQualityKeys.documents("c-1"), { items: [reading("j-1", "Leave rules 2024.pdf", { quality: 85, clean: 12, concerns: [{ page: 3, problem: "unsure" }] }), reading("j-2", "HRA table.pdf", {})] }],
];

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
  it("opens on Basics, with the six steps as buttons and the current one marked", async () => {
    const html = await render(<KnowledgeNewPage />, "/knowledge/new", "/knowledge/new", [[collectionKeys.wizard, W]]);
    for (const s of ["Basics", "Sources", "What to include", "Access", "Reading &amp; refresh", "Review"]) expect(html).toContain(s);
    expect(html).toContain('aria-current="step"');
    expect(html).toContain("Step 1 of 6: Basics");
    expect(html).toContain("Next: Sources");
    expect(html).toContain("Name");
  });

  it("stepper: one may go back or to the next step, never further ahead", () => {
    const html = step(<Stepper step={2} onStep={noop} />);
    expect(html).toContain("Step 1 of 6: Basics, done");
    expect(buttonTag(html, "Step 4 of 6")).not.toContain("disabled");
    expect(buttonTag(html, "Step 5 of 6")).toContain("disabled");
  });

  it("Basics: department from the directory, the knowledge owner defaults to you, and a name error shows", () => {
    const html = step(<BasicsStep w={W} d={draft({ name: "" })} edit={noop} errors={{ name: "Give the collection a name." }} meId="u-9" />);
    expect(html).toContain("Department");
    expect(html).toContain("Knowledge owner");
    expect(html).toContain("You (the creator)");
    expect(html).toContain("the server checks the role");
    expect(html).toContain("Give the collection a name.");
  });

  it("Sources: six tiles; the five connectors are disabled and say Not connected; uploads open the picker", () => {
    const html = step(<SourcesStep w={W} d={draft()} files={[]} picking onPick={noop} onFiles={noop} onRemove={noop} onDate={noop} />);
    for (const label of ["Upload files", "SharePoint", "Google Drive", "Windows share", "NIC e-Office", "Web pages"]) expect(html).toContain(label);
    for (const label of ["SharePoint", "Google Drive", "Windows share", "NIC e-Office", "Web pages"]) {
      const tag = buttonTag(html, label);
      expect(tag, label).toContain('aria-disabled="true"');
      expect(tag, label).toContain('tabindex="-1"');
    }
    expect(buttonTag(html, "Upload files")).not.toContain("aria-disabled");
    expect(html.match(/>Not connected</g)).toHaveLength(5);
    expect(html).toContain("Choose files");
    for (const fake of ["Test access", "Connect Google Drive", "Use sample files"]) expect(html, fake).not.toContain(fake);
  });

  it("Sources: chosen files show in the collection's sources with their count, size and a way to remove them", () => {
    const files = [chosen("Leave rules.pdf", 2048), chosen("HRA table draft.pdf", 1024)];
    const html = step(<SourcesStep w={W} d={draft()} files={files} picking={false} onPick={noop} onFiles={noop} onRemove={noop} onDate={noop} />);
    expect(html).toContain("Sources in this collection");
    expect(html).toContain("2 files · 3 KB");
    expect(html).toContain("Remove Leave rules.pdf");
    expect(html).toContain("Left out");
    expect(html).toContain("Added");
  });

  it("What to include: every type checked, the design's patterns, 200 MB, one copy, and the honest OCR note", () => {
    const html = step(<IncludeStep w={W} d={draft()} edit={noop} errors={none} />);
    expect(html).toContain("File types");
    expect((html.match(/checked=""/g) ?? []).length).toBe(2);
    expect(html).toContain("*draft*, */Archive/*, ~$*");
    expect(html).toContain("checked by the server");
    expect(html).toContain("last-modified time in this browser");
    expect(html).toContain("200 MB");
    expect(html).toContain("Keep one copy");
    expect(html).toContain("UTINIX_LENS_OCR");
    expect(html).not.toContain("Bengali");
  });

  it("Access: groups are real; mirroring and named people are disabled with their reason; owner uploads are off", () => {
    const html = step(<AccessStep w={W} d={draft()} edit={noop} errors={{ groups: "Choose at least one group." }} />);
    expect(html).toContain("Everyone in chosen groups");
    expect(html).toContain("Needs a connector; none is connected in this phase.");
    expect(html).toContain("Search filters by group, not by person");
    expect((html.match(/<input[^>]*type="radio"[^>]*>/g) ?? []).filter((tag) => tag.includes('disabled=""'))).toHaveLength(2);
    expect(html).toContain("HR-CO · 12 members");
    expect(html).toContain("Board · 1 member");
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain("Choose at least one group.");
    expect(html).toContain("always masked");
    expect(html).toContain("Comes in a later phase");
    expect(/<input[^>]*aria-label="Assistant owners can add documents[^"]*"[^>]*>/.exec(html)?.[0]).toContain("disabled");
  });

  it("Reading & refresh: the fixed versions text, no refresh schedule for uploads, and per-file dates when asked", () => {
    const plain = step(<ReadingStep w={W} d={draft()} edit={noop} errors={none} />);
    expect(plain).toContain("Reading profile");
    expect(plain).toContain("Effective date comes from");
    expect(plain).toContain("A file with the same name is a newer version");
    expect(plain).toContain("Uploads don’t need a refresh");
    expect(plain).not.toContain("Every night");
    const dated = step(<ReadingStep w={W} d={draft({ effectiveFrom: "I set it per file" })} edit={noop} errors={{ dates: "Set the effective date of 1 file." }} />);
    expect(dated).toContain("Set each file’s effective date");
    expect(dated).toContain("Set the effective date of 1 file.");
  });

  it("Review: the whole summary and only real figures, files chosen and their size", () => {
    const html = step(<ReviewStep w={W} d={draft({ department: "d-1", ownerId: "u-1" })} files={[chosen("Leave rules.pdf", 2048), chosen("notes draft.pdf")]} />);
    for (const text of ["Commercial", "Owner One", "Upload files · 1 file", "PDF, Word", "Groups: HR-CO · Internal", "Mask and publish", "Knowledge", "Files chosen", "Total size", "2 KB", "1 left out"]) {
      expect(html, text).toContain(text);
    }
    for (const fake of ["GPU", "Vault", "Pages to read"]) expect(html, fake).not.toContain(fake);
  });

  it("adds each file in turn, with its date, and keeps a refused file's reason in words", async () => {
    const items: FileUpload[] = [];
    const calls: [string, string, string | undefined][] = [];
    const ok = await addFiles(
      "c-1",
      [{ file: new File(["a"], "a.pdf"), effectiveFrom: "2026-04-01" }, { file: new File(["b"], "b.pdf") }],
      (batch, key, change) => {
        if (batch) items.push(...batch);
        else Object.assign(items.find((u) => u.key === key) ?? {}, change);
      },
      (collectionId, f, date) => {
        calls.push([collectionId, f.name, date]);
        return f.name === "b.pdf" ? Promise.reject(new ApiError(409, { code: "collection_duplicate" })) : Promise.resolve({ job_id: "j", state: "pending" });
      },
    );
    expect(ok).toBe(false);
    expect(calls).toEqual([["c-1", "a.pdf", "2026-04-01"], ["c-1", "b.pdf", undefined]]);
    expect(items.map((u) => u.state)).toEqual(["queued", "failed"]);
    expect(items[1]?.error).toMatch(/already in this collection/);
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

  it("shows the settings the wizard stored", async () => {
    const html = await render(<CollectionPage />, "/collection/:id", "/collection/c-1", [[collectionKeys.detail("c-1"), detail]]);
    for (const text of ["How it is set up", "PDF, Word", "*draft*, ~$*", "50 MB", "Keep one copy", "Hold for the owner&#x27;s review", "Knowledge", "Upload date", "Uploads don&#x27;t need a refresh"]) {
      expect(html, text).toContain(text);
    }
  });

  it("lists the documents with their status, the failure in words and where to review", async () => {
    const html = await render(<CollectionPage />, "/collection/:id/documents", "/collection/c-1/documents", [[collectionKeys.detail("c-1"), detail]]);
    for (const name of ["Leave rules 2024.pdf", "Transfer policy.pdf", "Old circular.pdf", "HRA table.pdf"]) expect(html).toContain(name);
    for (const status of ["Live", "Processing", "Quarantined", "Held"]) expect(html).toContain(status);
    expect(html).toContain("File is password-protected");
    expect(html).toContain('href="/knowledge/quarantine"');
  });

  it("hides the tabs that have no real data yet, and Reading quality until the server has answered", async () => {
    const html = await render(<CollectionPage />, "/collection/:id", "/collection/c-1", [[collectionKeys.detail("c-1"), detail]]);
    expect(html).toContain("Overview");
    expect(html).toContain('href="/collection/c-1/documents"');
    for (const tab of ["Sources", "Reading quality", "Sync history", "Settings", "Used by", "Sync now"]) expect(html, tab).not.toContain(tab);
  });
});

describe("Knowledge › one collection › Reading quality (KN-06)", () => {
  const page = [collectionKeys.detail("c-1"), detail] as [readonly unknown[], unknown];

  it("offers the tab, with how many documents to check, to a role the server lets read Read Quality", async () => {
    const html = await render(<CollectionPage />, "/collection/:id", "/collection/c-1", [page, ...readQuality]);
    expect(html).toContain('href="/collection/c-1/quality"');
    expect(html).toContain("Reading quality");
    expect(html).toContain("2 to check");
    // The overview is still what this address shows.
    expect(html).toContain("How it is set up");
  });

  it("shows this collection's figures and documents on the tab, and no other collection's", async () => {
    const html = await render(<CollectionPage />, "/collection/:id/quality", "/collection/c-1/quality", [page, ...readQuality]);
    for (const text of ["91%", "53 of 58", "5 of 6", "Documents to check", "Leave rules 2024.pdf", "85%", "Pages to check", "HRA table.pdf", "Nothing to check", "not a measured accuracy"]) {
      expect(html, text).toContain(text);
    }
    for (const other of ["Tariff orders", "77%", "93 of 120", "30 of 31", "How it is set up"]) expect(html, other).not.toContain(other);
    // The mockup's controls that have no backend are hidden, not mocked.
    for (const fake of ["Ask for a re-scan", "Re-read as table", "By kind of document", "Labels on every passage", "Sync history"]) expect(html, fake).not.toContain(fake);
  });

  it("says so when the collection has no reading yet, instead of a figure", async () => {
    const none = [readQualityKeys.collections, { items: [{ collection_id: "c-1", name: "HR rules and circulars", documents: 0, parts: 0, clean: 0, tables: 0, tables_clean: 0, to_check: 0 } satisfies ReadQualityCollection] }] as [readonly unknown[], unknown];
    const html = await render(<CollectionPage />, "/collection/:id/quality", "/collection/c-1/quality", [page, none, [readQualityKeys.documents("c-1"), { items: [] }]]);
    expect(html).toContain("Not measured");
    expect(html).toContain("No documents in this collection yet");
    expect(html).not.toMatch(/\d to check/);
  });

  it("hides the tab from a role the server refuses, and shows no figure at its address", async () => {
    const refused: [readonly unknown[], Error][] = [[readQualityKeys.collections, new ApiError(403, { code: "forbidden" })]];
    const overview = await render(<CollectionPage />, "/collection/:id", "/collection/c-1", [page], refused);
    expect(overview).toContain('href="/collection/c-1/documents"');
    expect(overview).not.toContain("Reading quality");
    expect(overview).not.toContain("/collection/c-1/quality");
    const direct = await render(<CollectionPage />, "/collection/:id/quality", "/collection/c-1/quality", [page], refused);
    expect(direct).toContain("You do not have access to this");
    expect(direct).not.toContain("Reading quality");
    for (const text of ["91%", "Leave rules 2024.pdf", "How it is set up"]) expect(direct, text).not.toContain(text);
  });
});
