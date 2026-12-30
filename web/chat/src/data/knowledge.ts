import type { KnowledgeDoc, UserRef } from "services/api/types";
import type { KnowledgeDocItem, KnowledgeItem, KnowledgeRole, KnowledgeSource } from "services/api/knowledge";
import { userById } from "data/users";

const u = (id: string): UserRef => {
  const found = userById(id);
  if (found === undefined) throw new Error(`mock user ${id} missing`);
  return found;
};

export const ME_ID = "u1";

type StageName = "uploading" | "reading" | "checkingPii" | "indexing";
export const STAGES: StageName[] = ["uploading", "reading", "checkingPii", "indexing"];
const STAGE_MS = 1200;

export interface MockKnowledgeDoc extends KnowledgeDocItem {
  /** Set while the doc is "ingesting"; the status is derived from elapsed time. */
  startedAt?: number;
  /** What the doc becomes once ingestion finishes. */
  finalStatus?: "live" | "held" | "review";
  finalNote?: string;
  finalQuality?: number;
}

export interface MockKnowledge {
  id: string;
  name: string;
  dept: string;
  ownerId: string;
  editorIds: string[];
  sensitivity: "internal" | "restricted";
  noAccess: boolean;
  count: number;
  quality: [number, number];
  sources: KnowledgeSource[];
  usedBy: string[];
  docs: MockKnowledgeDoc[];
  review: MockKnowledgeDoc[];
  mySuggestions: string[];
}

const doc = (
  id: string,
  name: string,
  type: string,
  byId: string,
  effectiveAt: string,
  status: KnowledgeDoc["status"],
  quality: number,
  pages: number,
  extra: Partial<MockKnowledgeDoc> = {},
): MockKnowledgeDoc => ({ id, name, type, by: u(byId), effectiveAt, status, quality, pages, ...extra });

const src = (icon: string, name: string, path: string, schedule: string): KnowledgeSource => ({ icon, name, path, schedule });

export const mockKnowledge: MockKnowledge[] = [
  {
    id: "k_tariff", name: "Tariff orders and supply code", dept: "Commercial", ownerId: "u1", editorIds: ["u7"],
    sensitivity: "internal", noAccess: false, count: 86, quality: [99.1, 98], mySuggestions: [],
    sources: [src("material-symbols:dns-outline-rounded", "File share", "\\\\docs\\regulatory", "Weekly, Monday")],
    usedBy: ["Regulatory Library", "Bill Explainer"],
    docs: [
      doc("kd_t1", "Tariff Order 2026-27.pdf", "PDF", "u1", "1 Apr 2026", "live", 99, 186),
      doc("kd_t2", "Supply Code 2025 (consolidated).pdf", "PDF", "u1", "1 Jul 2025", "live", 100, 94),
      doc("kd_t3", "Supply Code amendment 3.pdf", "PDF", "u7", "1 Nov 2026", "live", 98, 8),
      doc("kd_t4", "Tariff Order 2025-26.pdf", "PDF", "u1", "1 Apr 2025", "superseded", 99, 172),
      doc("kd_t5", "Schedule of charges 2019 (scanned).pdf", "PDF", "u7", "1 Apr 2019", "live", 86, 22, { note: "pp. 4, 9, 13 faded", reason: "pp. 4, 9, 13 faded" }),
      doc("kd_t6", "Consumer complaints register Nov.xlsx", "XLS", "u7", "Today", "held", 97, 1, { note: "Personal data found: 38 phone numbers", reason: "Personal data found: 38 phone numbers" }),
    ],
    review: [
      doc("kr_t1", "Tariff FAQ for call centre.docx", "DOC", "u9", "Today", "review", 100, 6, { note: "Suggested by Meera Pillai - Agents keep asking these", reason: "Agents keep asking these" }),
      doc("kr_t2", "Commission order on EV charging.pdf", "PDF", "u3", "Dec 9", "review", 97, 14, { note: "Suggested by Rina Mondal", reason: "Suggested by Rina Mondal" }),
    ],
  },
  {
    id: "k_circulars", name: "Commercial circulars", dept: "Commercial", ownerId: "u1", editorIds: ["u7", "u3"],
    sensitivity: "internal", noAccess: false, count: 1240, quality: [97.8, 94], mySuggestions: [],
    sources: [
      src("material-symbols:description-outline-rounded", "NIC e-Office", "Commercial circulars, Office orders", "Daily 02:00"),
      src("material-symbols:upload-rounded", "Uploads", "Added by people", "As added"),
    ],
    usedBy: ["Letter and Circular Drafter", "Regulatory Library"],
    docs: [
      doc("kd_c1", "Circular COM-2026-118.pdf", "PDF", "u1", "2 Dec 2026", "live", 99, 3),
      doc("kd_c2", "Office order OO-44-2026.pdf", "PDF", "u7", "28 Nov 2026", "live", 98, 2),
      doc("kd_c3", "Circular COM-2026-097.pdf", "PDF", "u3", "14 Oct 2026", "live", 97, 4),
    ],
    review: [],
  },
  {
    id: "k_billing", name: "Billing exception codes", dept: "Billing Operations", ownerId: "u1", editorIds: [],
    sensitivity: "internal", noAccess: false, count: 4, quality: [100, 100], mySuggestions: [],
    sources: [src("material-symbols:upload-rounded", "Uploads", "Added by people", "As added")],
    usedBy: ["Bill Explainer"],
    docs: [
      doc("kd_b1", "Exception codes E01-E19.xlsx", "XLS", "u1", "1 Oct 2026", "live", 100, 1),
      doc("kd_b2", "Bill format explained.pdf", "PDF", "u1", "1 Oct 2026", "live", 99, 12),
    ],
    review: [],
  },
  {
    id: "k_sops", name: "Meter reading SOPs", dept: "Billing Operations", ownerId: "u7", editorIds: ["u1"],
    sensitivity: "internal", noAccess: false, count: 23, quality: [96.4, 91], mySuggestions: [],
    sources: [src("material-symbols:cloud-outline-rounded", "SharePoint", "Billing Ops > Documents > SOPs", "Live")],
    usedBy: ["Safety & SOP Assistant"],
    docs: [
      doc("kd_s1", "Meter Reading SOP v3.pdf", "PDF", "u7", "1 Dec 2026", "live", 98, 38),
      doc("kd_s2", "Handheld device guide.pdf", "PDF", "u7", "1 Sep 2026", "live", 95, 20),
    ],
    review: [],
  },
  {
    id: "k_hr", name: "HR rules and circulars", dept: "HR", ownerId: "u6", editorIds: [],
    sensitivity: "internal", noAccess: false, count: 412, quality: [97.8, 94], mySuggestions: [],
    sources: [src("material-symbols:cloud-outline-rounded", "SharePoint", "HR site > Policies", "Daily 02:00")],
    usedBy: ["HR Policy Assistant"],
    docs: [
      doc("kd_h1", "HR Leave Rules 2024.pdf", "PDF", "u6", "1 Apr 2024", "live", 99, 64),
      doc("kd_h2", "Circular C-17-2025.pdf", "PDF", "u6", "12 Mar 2025", "live", 98, 3),
    ],
    review: [],
  },
  {
    id: "k_safety", name: "Safety manuals and SOPs", dept: "Field Operations", ownerId: "u10", editorIds: [],
    sensitivity: "internal", noAccess: false, count: 168, quality: [98.6, 96], mySuggestions: [],
    sources: [src("material-symbols:cloud-outline-rounded", "SharePoint", "O&M site", "Weekly, Sunday")],
    usedBy: ["Safety & SOP Assistant"],
    docs: [doc("kd_f1", "Safety Manual 2023.pdf", "PDF", "u10", "1 Jan 2023", "live", 99, 188)],
    review: [],
  },
  {
    id: "k_contracts", name: "Contracts and PPAs", dept: "Legal", ownerId: "u5", editorIds: [],
    sensitivity: "restricted", noAccess: true, count: 230, quality: [95.4, 90], mySuggestions: [],
    sources: [src("material-symbols:dns-outline-rounded", "Documentum", "Contracts", "Weekly, Friday")],
    usedBy: [],
    docs: [],
    review: [],
  },
];

export const knowledgeCollections = mockKnowledge;
export const knowledgeById = (id: string): MockKnowledge | undefined =>
  mockKnowledge.find((k) => k.id === id);

// Search/global code reads these.
export const roleOf = (k: MockKnowledge): KnowledgeRole =>
  k.ownerId === ME_ID ? "owner" : k.editorIds.includes(ME_ID) ? "editor" : k.noAccess ? "none" : "reader";

/** Advance ingestion based on elapsed time; mutates collection counts once on completion. */
export const settleDoc = (k: MockKnowledge, d: MockKnowledgeDoc): MockKnowledgeDoc => {
  if (d.startedAt === undefined) return d;
  const elapsed = Date.now() - d.startedAt;
  const step = Math.floor(elapsed / STAGE_MS);
  if (step < STAGES.length) {
    d.status = "processing";
    d.stage = STAGES[step] ?? "indexing";
    return d;
  }
  delete d.startedAt;
  delete d.stage;
  const final = d.finalStatus ?? "live";
  d.status = final;
  if (d.finalQuality !== undefined) d.quality = d.finalQuality;
  if (d.finalNote !== undefined) {
    d.note = d.finalNote;
    d.reason = d.finalNote;
  }
  if (final === "live") k.count += 1;
  return d;
};

export const toKnowledgeItem = (k: MockKnowledge, withDocs: boolean): KnowledgeItem => {
  const docs = k.docs.map((d) => settleDoc(k, d));
  return {
    id: k.id,
    name: k.name,
    dept: k.dept,
    owner: u(k.ownerId),
    editors: k.editorIds.map(u),
    sensitivity: k.sensitivity,
    noAccess: k.noAccess,
    count: k.count,
    quality: k.quality,
    role: roleOf(k),
    sources: k.noAccess ? [] : k.sources,
    usedBy: k.usedBy,
    reviewCount: k.review.length,
    canReview: roleOf(k) === "owner",
    mySuggestions: k.mySuggestions,
    ...(withDocs && !k.noAccess && { docs: docs.map(stripInternal), review: k.review.map(stripInternal) }),
  };
};

export const stripInternal = (d: MockKnowledgeDoc): KnowledgeDocItem => {
  const out: KnowledgeDocItem = { id: d.id, name: d.name, status: d.status };
  if (d.type !== undefined) out.type = d.type;
  if (d.by !== undefined) out.by = d.by;
  if (d.effectiveAt !== undefined) out.effectiveAt = d.effectiveAt;
  if (d.quality !== undefined) out.quality = d.quality;
  if (d.pages !== undefined) out.pages = d.pages;
  if (d.stage !== undefined) out.stage = d.stage;
  if (d.reason !== undefined) out.reason = d.reason;
  if (d.note !== undefined) out.note = d.note;
  return out;
};

const kindOf = (n: string): string =>
  /\.xlsx?$|\.csv$/i.test(n) ? "XLS" : /\.docx?$/i.test(n) ? "DOC" : /\.pptx?$/i.test(n) ? "PPT" : /\.(png|jpe?g)$/i.test(n) ? "IMG" : "PDF";

/** Names that look like they contain personal data are held at ingress (I-6). */
const looksPersonal = (n: string): boolean => /register|aadhaar|phone|consumer|kyc|complaint/i.test(n);

let docSeq = 0;

export const ingest = (
  k: MockKnowledge,
  names: string[],
  opts: { pages?: number; eff?: string; quality?: number; note?: string } = {},
): MockKnowledgeDoc[] => {
  const out = names.map((name, i) => {
    const held = looksPersonal(name);
    const d = doc(
      `kd_${Date.now().toString(36)}_${String((docSeq += 1))}`,
      name,
      kindOf(name),
      ME_ID,
      opts.eff ?? "Today",
      "processing",
      0,
      opts.pages ?? 2 + ((name.length * 3) % 40),
      {
        stage: "uploading",
        startedAt: Date.now() + i * 300,
        finalStatus: held ? "held" : "live",
        finalQuality: opts.quality ?? 97 + (name.length % 3),
        ...(held && { finalNote: "Personal data found: 38 phone numbers" }),
        ...(opts.note !== undefined && !held && { finalNote: opts.note }),
      },
    );
    return d;
  });
  k.docs.unshift(...out);
  return out;
};

export const SAMPLE_FILES: Array<{ name: string; opts: { pages?: number; eff?: string; quality?: number; note?: string } }> = [
  { name: "Schedule of miscellaneous charges 2026.pdf", opts: { pages: 18, eff: "1 Dec 2026" } },
  { name: "Meter rent circular C-41-2026 (scanned).pdf", opts: { pages: 3, quality: 88, note: "p. 2 faded stamp over the table" } },
  { name: "Consumer complaints register Dec.xlsx", opts: { pages: 1 } },
];
