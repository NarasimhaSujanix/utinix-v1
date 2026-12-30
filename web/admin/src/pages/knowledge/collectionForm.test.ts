import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { CollectionRow, CollectionWizard } from "../../api/live/collections";
import {
  DEFAULT_EXCLUDE, createErrorText, firstStepWithErrors, globToRegExp, matchesAny, precheck, runCreate, sizeChoices, startDraft, toNewCollection,
  uploadErrorText, validateDraft, validateStep, willUpload, type ChosenFile, type CollectionDraft,
} from "./collectionForm";

const MIB = 1024 * 1024;

const wizard = (over: Partial<CollectionWizard> = {}): CollectionWizard => ({
  sourceTypes: [], departments: ["Commercial"], departmentOptions: [{ id: "d-1", name: "Commercial" }],
  owners: [{ id: "u-1", name: "Owner One", department: "Commercial" }, { id: "u-2", name: "Owner Two", department: "" }],
  groups: [{ name: "HR-CO", members: 12 }], fileTypes: ["PDF", "Word"],
  fileTypeOptions: [{ label: "PDF", extensions: ["pdf"] }, { label: "Word", extensions: ["docx"] }], maxFileMb: 200,
  sensitivities: ["Public", "Internal", "Restricted"], piiRules: ["Mask and publish", "Hold for the owner's review"], profiles: ["Knowledge"],
  effectiveFrom: ["The document's own date, else when it is read", "Upload date", "I set it per file"], schedules: [], sharepointSites: [],
  sharepointLibraries: [], driveFolders: [], eofficeCategories: [], sampleFiles: [], ...over,
});

const draft = (over: Partial<CollectionDraft> = {}): CollectionDraft => ({ ...startDraft(wizard()), name: "HR rules", groups: ["HR-CO"], ...over });
const file = (name: string, size = 10, lastModified = Date.now()) => ({ name, size, lastModified });
const chosen = (name: string, date = ""): ChosenFile => ({ key: name, file: new File(["x"], name), date });

describe("new collection draft (AD-KN-02)", () => {
  it("starts with the design's defaults: every type, its leave-out patterns, one copy, Internal, the first rule of each", () => {
    expect(startDraft(wizard())).toEqual({
      name: "", description: "", department: "", ownerId: "", fileTypes: ["PDF", "Word"], exclude: DEFAULT_EXCLUDE, after: "", maxFileMb: 200,
      duplicates: "Keep one copy", groups: [], sensitivity: "Internal", pii: "Mask and publish", profile: "Knowledge",
      effectiveFrom: "The document's own date, else when it is read",
    });
    expect(startDraft(wizard({ sensitivities: ["Restricted"] })).sensitivity).toBe("Restricted");
  });

  it("makes the signed-in person the owner only when they may own a collection; else the creator ('')", () => {
    expect(startDraft(wizard(), "u-2").ownerId).toBe("u-2");
    expect(startDraft(wizard(), "u-9").ownerId).toBe("");
  });

  it("offers sizes up to what one stored file can be", () => {
    expect(sizeChoices(200)).toEqual([10, 50, 200]);
    expect(sizeChoices(60)).toEqual([10, 50]);
    expect(sizeChoices(5)).toEqual([5]);
  });

  it("checks each step for what it needs", () => {
    expect(validateStep(0, draft({ name: " " })).name).toBeDefined();
    expect(validateStep(1, draft({ name: " " }))).toEqual({});
    expect(validateStep(2, draft({ fileTypes: [] })).fileTypes).toBeDefined();
    expect(validateStep(3, draft({ groups: [] })).groups).toBeDefined();
    expect(validateDraft(draft())).toEqual({});
    expect(Object.keys(validateDraft(draft({ name: "", groups: [], fileTypes: [] }))).sort()).toEqual(["fileTypes", "groups", "name"]);
  });

  it("needs a date for every file that will upload when the collection sets it per file", () => {
    const d = draft({ effectiveFrom: "I set it per file" });
    const options = wizard().fileTypeOptions;
    expect(validateStep(4, d, [chosen("a.pdf"), chosen("b.pdf", "2026-04-01")], options).dates).toMatch(/1 file\b/);
    // A file left out by the pre-check needs no date.
    expect(validateStep(4, d, [chosen("setup.exe"), chosen("b.pdf", "2026-04-01")], options)).toEqual({});
    expect(firstStepWithErrors(d, [chosen("a.pdf")], options)).toBe(4);
    expect(firstStepWithErrors(draft({ name: "" }), [], options)).toBe(0);
    expect(firstStepWithErrors(draft(), [], options)).toBeNull();
  });

  it("sends the stored settings, trimmed, with '' as the server's default and nothing about who is asking (I-2)", () => {
    const body = toNewCollection(draft({ name: " HR rules ", description: " Leave ", department: "d-1", exclude: " *draft* ,, ~$* " }));
    expect(body).toEqual({
      name: "HR rules", description: "Leave", groups: ["HR-CO"], sensitivity: "Internal", department: "d-1", ownerId: null,
      fileTypes: ["PDF", "Word"], exclude: "*draft*, ~$*", maxFileMb: 200, duplicates: "Keep one copy", pii: "Mask and publish",
      profile: "Knowledge", effectiveFrom: "The document's own date, else when it is read",
    });
    expect(toNewCollection(draft({ ownerId: "u-2", exclude: " " }))).toMatchObject({ ownerId: "u-2", department: null, exclude: null });
  });
});

describe("leave-out patterns and the pre-check", () => {
  it("matches globs on the whole name, case-insensitively, as the server does", () => {
    expect(matchesAny("Tariff DRAFT v2.pdf", ["*draft*"])).toBe(true);
    expect(matchesAny("~$Leave rules.docx", ["~$*"])).toBe(true);
    expect(matchesAny("Leave rules.docx", ["~$*", "*draft*"])).toBe(false);
    expect(globToRegExp("circular-??.pdf").test("circular-07.pdf")).toBe(true);
    expect(globToRegExp("circular-[0-9].pdf").test("circular-x.pdf")).toBe(false);
    expect(globToRegExp("circular-[!0-9].pdf").test("circular-x.pdf")).toBe(true);
    expect(globToRegExp("a.(b)+c").test("a.(b)+c")).toBe(true);
    // A folder pattern never matches a bare file name from the browser.
    expect(matchesAny("Archive.pdf", ["*/Archive/*"])).toBe(false);
  });

  it("says why a file will be left out: type, pattern, size, changed-after", () => {
    const options = wizard().fileTypeOptions;
    const d = draft({ fileTypes: ["PDF"], maxFileMb: 10, after: "2026-01-01" });
    expect(precheck(file("Leave.pdf", MIB, new Date("2026-03-01T10:00:00").getTime()), d, options)).toBeNull();
    expect(precheck(file("Leave.docx"), d, options)).toMatch(/file types/);
    expect(precheck(file("Leave draft.pdf"), d, options)).toMatch(/leave out/);
    expect(precheck(file("Big.pdf", 11 * MIB), d, options)).toMatch(/10 MB/);
    expect(precheck(file("Old.pdf", 1, new Date("2025-12-31T10:00:00").getTime()), d, options)).toMatch(/changed after/);
    expect(willUpload([chosen("a.pdf"), chosen("a draft.pdf")], d, options).map((f) => f.key)).toEqual(["a.pdf"]);
  });
});

describe("the create flow", () => {
  const row = { id: "c-1" } as CollectionRow;

  it("creates, adds the files and opens the collection when every file was added", async () => {
    const open = vi.fn();
    const onCreated = vi.fn();
    expect(await runCreate({ create: () => Promise.resolve(row), onCreated, addFiles: () => Promise.resolve(true), open })).toBe("opened");
    expect(onCreated).toHaveBeenCalledWith(row);
    expect(open).toHaveBeenCalledWith(row);
  });

  it("stays on the page when a file was not added, so its error can be read", async () => {
    const open = vi.fn();
    expect(await runCreate({ create: () => Promise.resolve(row), onCreated: vi.fn(), addFiles: () => Promise.resolve(false), open })).toBe("files_failed");
    expect(open).not.toHaveBeenCalled();
  });

  it("adds no file when the create is refused", async () => {
    const addFiles = vi.fn(() => Promise.resolve(true));
    const refused = new ApiError(409, { code: "collection_name_taken" });
    await expect(runCreate({ create: () => Promise.reject(refused), onCreated: vi.fn(), addFiles, open: vi.fn() })).rejects.toBe(refused);
    expect(addFiles).not.toHaveBeenCalled();
  });
});

describe("problems in words", () => {
  it("explains the create problems a knowledge owner can act on", () => {
    expect(createErrorText(new ApiError(409, { code: "name_taken" }))).toMatch(/already exists/);
    expect(createErrorText(new ApiError(403, { code: "forbidden" }))).toMatch(/knowledge owners/);
    expect(createErrorText(new ApiError(400, { code: "invalid_owner" }))).toMatch(/knowledge owner or platform admin/);
    expect(createErrorText(new ApiError(400, { code: "unknown_department" }))).toMatch(/department/);
    expect(createErrorText(new ApiError(400, { code: "something_new", detail: "Check these fields: name." }))).toBe("Check these fields: name.");
  });

  it("explains each file's refusal from its problem code", () => {
    expect(uploadErrorText(new ApiError(409, { code: "collection_duplicate" }))).toMatch(/already in this collection/);
    expect(uploadErrorText(new ApiError(415, { code: "collection_file_type" }))).toMatch(/type of file/);
    expect(uploadErrorText(new ApiError(422, { code: "collection_file_excluded" }))).toMatch(/leave out/);
    expect(uploadErrorText(new ApiError(413, { code: "collection_file_too_large" }))).toMatch(/largest file/);
    expect(uploadErrorText(new ApiError(422, { code: "effective_date_required" }))).toMatch(/effective date/);
    expect(uploadErrorText(new ApiError(422, { code: "other", detail: "Something else." }))).toBe("Something else.");
    expect(uploadErrorText("boom")).toBe("The file could not be added.");
  });
});
