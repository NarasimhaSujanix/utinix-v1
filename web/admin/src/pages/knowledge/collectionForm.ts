// The new-collection wizard's rules, apart from the page so they can be tested on their own: the
// draft and its defaults, what each step needs, the body the server reads, the client-side file
// pre-check (the server enforces the same includes again at ingestion) and problems in words.
import { ApiError } from "../../api/client";
import { PER_FILE_DATE, type CollectionRow, type CollectionWizard, type Duplicates, type FileTypeOption, type NewCollection } from "../../api/live/collections";

export const STEPS = ["Basics", "Sources", "What to include", "Access", "Reading & refresh", "Review"] as const;

/** The design's leave-out patterns: drafts, archive folders and Office lock files. */
export const DEFAULT_EXCLUDE = "*draft*, */Archive/*, ~$*";

const SIZE_CHOICES_MB = [10, 50, 200];
const MIB = 1024 * 1024;

export interface CollectionDraft {
  name: string;
  description: string;
  /** A department id; "" for none. */
  department: string;
  /** The knowledge owner's user id; "" for the creator. */
  ownerId: string;
  fileTypes: string[];
  exclude: string;
  /** YYYY-MM-DD; "" for any. Browser-only: it filters the files chosen here. */
  after: string;
  maxFileMb: number;
  duplicates: Duplicates;
  groups: string[];
  sensitivity: string;
  pii: string;
  profile: string;
  effectiveFrom: string;
}

/** One file chosen in the wizard, with its own first day in force when the collection asks for one. */
export interface ChosenFile {
  key: string;
  file: File;
  /** YYYY-MM-DD; "" when not set. */
  date: string;
}

export type DraftField = "name" | "fileTypes" | "groups" | "dates";
export type DraftErrors = Partial<Record<DraftField, string>>;

/** The sizes offered for "Largest file", never above what one stored file can be. */
export function sizeChoices(maxMb: number): number[] {
  const under = SIZE_CHOICES_MB.filter((mb) => mb <= maxMb);
  return under.length ? under : [maxMb];
}

const first = (options: string[]): string => options[0] ?? "";

/** Internal when offered; every file type; the design's leave-out patterns; one copy; the creator owns it. */
export const startDraft = (w: CollectionWizard, meId = ""): CollectionDraft => ({
  name: "",
  description: "",
  department: "",
  ownerId: w.owners.some((o) => o.id === meId) ? meId : "",
  fileTypes: w.fileTypeOptions.map((t) => t.label),
  exclude: DEFAULT_EXCLUDE,
  after: "",
  maxFileMb: Math.max(...sizeChoices(w.maxFileMb)),
  duplicates: "Keep one copy",
  groups: [],
  sensitivity: w.sensitivities.includes("Internal") ? "Internal" : first(w.sensitivities),
  pii: first(w.piiRules),
  profile: first(w.profiles),
  effectiveFrom: first(w.effectiveFrom),
});

export const perFileDates = (d: Pick<CollectionDraft, "effectiveFrom">): boolean => d.effectiveFrom === PER_FILE_DATE;

/** What stops the person leaving step `step` (0-based). The review step checks everything. */
export function validateStep(step: number, d: CollectionDraft, files: ChosenFile[] = [], options: FileTypeOption[] = []): DraftErrors {
  const errors: DraftErrors = {};
  const all = step >= STEPS.length - 1;
  if ((all || step === 0) && !d.name.trim()) errors.name = "Give the collection a name.";
  if ((all || step === 2) && !d.fileTypes.length) errors.fileTypes = "Choose at least one file type.";
  if ((all || step === 3) && !d.groups.length) errors.groups = "Choose at least one group. Only these groups can find its documents.";
  if ((all || step === 4) && perFileDates(d)) {
    const missing = files.filter((f) => precheck(f.file, d, options) === null && !f.date).length;
    if (missing) errors.dates = `Set the effective date of ${String(missing)} file${missing === 1 ? "" : "s"}.`;
  }
  return errors;
}

export const validateDraft = (d: CollectionDraft, files: ChosenFile[] = [], options: FileTypeOption[] = []): DraftErrors =>
  validateStep(STEPS.length - 1, d, files, options);

/** The first step with a problem, so Create can send the person back to it. */
export function firstStepWithErrors(d: CollectionDraft, files: ChosenFile[], options: FileTypeOption[]): number | null {
  for (let step = 0; step < STEPS.length - 1; step++) if (Object.keys(validateStep(step, d, files, options)).length) return step;
  return null;
}

/** The body the server reads. Who is asking comes from the session (I-2); "" means the default. */
export const toNewCollection = (d: CollectionDraft): NewCollection => ({
  name: d.name.trim(),
  description: d.description.trim(),
  groups: d.groups,
  sensitivity: d.sensitivity,
  department: d.department || null,
  ownerId: d.ownerId || null,
  fileTypes: d.fileTypes,
  exclude: patterns(d.exclude).join(", ") || null,
  maxFileMb: d.maxFileMb,
  duplicates: d.duplicates,
  pii: d.pii,
  profile: d.profile,
  effectiveFrom: d.effectiveFrom,
});

// ---- the client-side pre-check ----------------------------------------------------------------

/** The leave-out patterns, trimmed, without empty ones. */
export const patterns = (exclude: string): string[] => exclude.split(",").map((p) => p.trim()).filter(Boolean);

/** A shell glob as a whole-name, case-insensitive pattern: `*` any run, `?` one character, `[...]` a set (`[!...]` not). */
export function globToRegExp(glob: string): RegExp {
  let out = "";
  for (let i = 0; i < glob.length; i++) {
    const c = glob.charAt(i);
    if (c === "*") out += ".*";
    else if (c === "?") out += ".";
    else if (c === "[") {
      const end = glob.indexOf("]", i + 2);
      if (end < 0) { out += "\\["; continue; }
      let set = glob.slice(i + 1, end);
      const negate = set.startsWith("!");
      if (negate) set = set.slice(1);
      out += `[${negate ? "^" : ""}${set.replace(/[\\\]^]/g, "\\$&")}]`;
      i = end;
    } else out += c.replace(/[.+^${}()|\\/\]-]/g, "\\$&");
  }
  return new RegExp(`^${out}$`, "is");
}

export const matchesAny = (name: string, globs: string[]): boolean => globs.some((g) => globToRegExp(g).test(name));

export const extensionOf = (name: string): string => /\.([A-Za-z0-9]{1,10})$/.exec(name)?.[1]?.toLowerCase() ?? "";

/** The extensions of the chosen types. */
export const allowedExtensions = (types: string[], options: FileTypeOption[]): Set<string> =>
  new Set(options.filter((o) => types.includes(o.label)).flatMap((o) => o.extensions));

/** Start of a YYYY-MM-DD day in this browser's time, as epoch milliseconds. */
const dayStart = (iso: string): number => new Date(`${iso}T00:00:00`).getTime();

/**
 * Why a chosen file will be left out, or null when it will be uploaded. The server refuses the
 * same files at ingestion; "changed after" uses the browser's last-modified time, so only here.
 */
export function precheck(file: Pick<File, "name" | "size" | "lastModified">, d: CollectionDraft, options: FileTypeOption[]): string | null {
  if (options.length && !allowedExtensions(d.fileTypes, options).has(extensionOf(file.name))) return "Not one of the file types this collection takes.";
  if (matchesAny(file.name, patterns(d.exclude))) return "Matches a “leave out” pattern.";
  if (file.size > d.maxFileMb * MIB) return `Larger than the largest file, ${String(d.maxFileMb)} MB.`;
  if (d.after && file.lastModified < dayStart(d.after)) return "Not changed after the date you chose.";
  return null;
}

export const willUpload = (files: ChosenFile[], d: CollectionDraft, options: FileTypeOption[]): ChosenFile[] =>
  files.filter((f) => precheck(f.file, d, options) === null);

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${String(bytes)} B`;
  if (bytes < MIB) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 * MIB) return `${(bytes / MIB).toFixed(1)} MB`;
  return `${(bytes / (1024 * MIB)).toFixed(2)} GB`;
}

// ---- the create flow ---------------------------------------------------------------------------

export interface CreateFlow {
  create: () => Promise<CollectionRow>;
  /** Uploads every file into the new collection; true when every one was added. */
  addFiles: (row: CollectionRow) => Promise<boolean>;
  onCreated: (row: CollectionRow) => void | Promise<void>;
  open: (row: CollectionRow) => void;
}

/** Create the collection, then its files; open it only when every file was added. */
export async function runCreate(flow: CreateFlow): Promise<"opened" | "files_failed"> {
  const row = await flow.create();
  await flow.onCreated(row);
  if (!(await flow.addFiles(row))) return "files_failed";
  flow.open(row);
  return "opened";
}

// ---- problems in words -------------------------------------------------------------------------

const CREATE_CODES: Record<string, string> = {
  unknown_department: "That department is no longer in the directory. Choose another.",
  invalid_owner: "The knowledge owner must be an active knowledge owner or platform admin. Choose another.",
  file_types_required: "Choose at least one file type.",
  invalid_file_types: "One of the file types is not offered any more. Go back and choose again.",
  invalid_exclude: "There are too many or too long “leave out” patterns: at most 20 of 100 characters.",
  unknown_groups: "A group is no longer in the directory. Go back and choose again.",
  groups_required: "Choose at least one group.",
};

/** The create call's problems, in words a knowledge owner can act on. */
export function createErrorText(e: Error): string {
  if (e instanceof ApiError) {
    if (e.status === 409) return "A collection with this name already exists. Choose another name.";
    if (e.status === 403) return "Only knowledge owners and platform admins can create collections.";
    if (e.status === 401) return "You are signed out. Sign in again, then create the collection.";
    const known = CREATE_CODES[e.code];
    if (known) return known;
  }
  return e.message;
}

const UPLOAD_CODES: Record<string, string> = {
  collection_file_type: "This collection does not take this type of file.",
  collection_file_excluded: "The file name matches one of the collection’s “leave out” patterns.",
  collection_file_too_large: "The file is larger than the collection’s largest file.",
  collection_duplicate: "The same file is already in this collection.",
  effective_date_required: "This collection needs an effective date for each file.",
  too_large: "The file is larger than one stored file can be (200 MB).",
  type_not_allowed: "This type of file is not accepted.",
  unsupported_type: "This type of file is not supported.",
  type_mismatch: "The file’s name and content do not match.",
  macros_present: "The file has macros or scripts.",
  archive_not_supported: "Archives are not accepted.",
  empty_document: "The file is empty.",
  encrypted: "The file is password-protected.",
  upload_timeout: "The upload took too long. Try again.",
  storage_unavailable: "The file store is not answering. Try again later.",
  unknown_reference: "The collection or the stored file could not be found.",
};

/** Why one file was not added, in words. */
export function uploadErrorText(e: unknown): string {
  if (e instanceof ApiError) return UPLOAD_CODES[e.code] ?? e.message;
  return e instanceof Error ? e.message : "The file could not be added.";
}
