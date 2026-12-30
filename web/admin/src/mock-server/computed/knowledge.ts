// Knowledge collections (prototype p7): the collection actions not built yet (sources, syncs,
// document and quality actions, access and settings) and Knowledge › Sources, on the shared demo
// model. The list, wizard, create, detail and uploads are live (src/api/live/collections.ts).
// A collection's id is its index in D.collections, as in the mockup.
import type { ActionResult } from "../../api/types/common";
import type {
  CollectionUpdate,
  DocumentAction,
  DriveConnect,
  KnowledgeSource,
  KnowledgeSourceConnect,
  KnowledgeSourcesView,
  QualityAction,
  SourceAdd,
  SourceKind,
  SourceTest,
  SourceTestResult,
  SourceUpdate,
} from "../../api/types/knowledge";
import { D, type CollectionTuple } from "../model/db";
import { KS_ABOUT, KS_KINDS, KS_NAMES, KS_TEST, isKs, kindOfText, ksColls, ksOn, ksrc, type KSrc, type KsKind } from "../model/knowSources";
import { Problem, bodyOf, type Computed } from "./types";

const LABEL: Record<SourceKind, [string, string]> = {
  upload: ["Upload files", "Drag in files or a folder. Stored in your Utinix store."],
  sharepoint: ["SharePoint / OneDrive", "A site, library or folders. Permissions kept."],
  gdrive: ["Google Drive", "A shared drive or folders. Sharing kept."],
  share: ["Windows file share", "A path on a file server, read with a service account."],
  eoffice: ["NIC e-Office", "File categories from e-Office, as each user."],
  web: ["Web pages", "Approved sites, re-checked on a schedule."],
  dms: ["Documentum", "Cabinets and folders, read with a read-only service user."],
  snow: ["ServiceNow knowledge", "Knowledge-base articles, read with an integration user."],
  other: ["Other connector", ""],
};
const FOUND: Partial<Record<SourceKind, [number, string]>> = {
  sharepoint: [1658, "Read-only access confirmed · 1,658 files in 7 folders · permissions readable"],
  gdrive: [520, "Connected · 520 files in 3 folders · sharing readable"],
  share: [2311, "Path reachable · 2,311 files · NTFS groups readable"],
  eoffice: [740, "Connected · 740 files in 2 categories"],
  web: [64, "2 sites reachable · 64 pages found"],
  dms: [230, "Read-only access confirmed · 230 files in Contracts · permissions readable"],
  snow: [640, "Connected · 640 articles in the IT knowledge base · roles readable"],
};
const kindOf = kindOfText;
const driveOn = () => ksOn("gdrive");
const ok = (message: string): ActionResult => ({ ok: true, message });
function ksKind(k: string | undefined): KsKind {
  if (!k || !isKs(k)) throw new Problem(404, "not_found", "No such source system.");
  return k;
}

interface Src { k: SourceKind; name: string; path: string; sched: string; last: string; st: string; files: number; perms: string }
interface Doc { n: string; t: string; path: string; ver: string; st: string; eff: string; pages: number; qual: number; tbls: number; by: string; note: string }
interface Meta {
  desc: string; sens: string; perm: string; groups: string[]; pii: string; ownerUploads: boolean; profile: string; version: string;
  sources: Src[]; docs: Doc[]; syncs: [string, string, number, number, number, number, string][]; used: string[];
  q: { clean: number; tables: number; labelled: number; scripts: string[]; pages: number; low: [string, string, string, string][] };
  /** First read: when it started and how many files it covers. */
  ing: { started: number; total: number } | null;
}
const metas = new Map<CollectionTuple, Meta>();
const DOCSETS: Record<number, string[]> = {
  0: ["HR Leave Rules 2024.pdf", "Circular C-17-2025 Maternity leave.pdf", "Office Order 14-2024 Transfers.pdf", "HRA rates 2025.xlsx", "Leave Rules 2019.pdf", "Contract staff wages notification.pdf", "Medical reimbursement scheme.docx", "Promotion policy 2023.pdf"],
  1: ["Tariff Order 2026-27.pdf", "Tariff Order 2025-26.pdf", "Supply Code 2025 (consolidated).pdf", "Supply Code amendment 3.pdf", "Standards of Performance Regulations.pdf", "Net metering regulations.pdf"],
};
const ftype = (n: string) => (/xlsx?$/.test(n) ? "XLS" : /docx?$/.test(n) ? "DOC" : "PDF");

function col(id: string | undefined): [CollectionTuple, number] {
  const i = Number(id);
  const c = D.collections[i];
  if (!c || !Number.isInteger(i)) throw new Problem(404, "not_found", "No such collection.");
  return [c, i];
}

/** What each seeded collection's source includes and how often it refreshes (the prototype's picker selections). */
const SEL: Record<string, { path: string; sched: string }> = {
  "HR rules and circulars": { path: "sites/hr › Documents › Policies", sched: "Daily 02:00" },
  "Tariff orders and supply code": { path: "\\\\docs\\regulatory", sched: "Weekly, Monday" },
  "Commercial circulars": { path: "Commercial circulars", sched: "Daily 02:00" },
  "Safety manuals and SOPs": { path: "sites/operations › Documents › Policies", sched: "Weekly, Sunday" },
  "IT known errors": { path: "IT knowledge base", sched: "Hourly" },
  "Contracts and PPAs": { path: "Contracts", sched: "Weekly, Friday" },
  "Board papers": { path: "\\\\fs03\\board", sched: "Manual only" },
  "Tender documents 2026": { path: "\\\\fs02\\eproc-export", sched: "Daily 03:00" },
  "Meter reading SOPs": { path: "sites/commercial › Documents › Policies › Meter reading", sched: "Live (change notifications)" },
};

function meta(c: CollectionTuple, i: number): Meta {
  const have = metas.get(c);
  if (have) return have;
  const k = kindOf(c[8]);
  const names = DOCSETS[i] ?? Array.from({ length: 7 }, (_, j) => `${c[0].split(" ")[0] ?? ""} document ${String(j + 1).padStart(3, "0")}.pdf`);
  const st = ["Indexed", "Indexed", "Indexed", "Indexed", "Superseded", "Needs review", "Held", "Failed"];
  const m: Meta = {
    desc: `Documents for ${c[1]} staff.`,
    sens: /Confidential|restricted/i.test(c[8]) ? "Restricted" : "Internal",
    perm: /Confidential/.test(c[8]) ? "Named people" : "Mirror source",
    groups: [c[1] === "HR" ? "HR-CO" : c[1] === "Commercial" ? "Commercial-CO" : c[1] === "Operations" ? "O&M-Div2" : "Admins", c[1] === "HR" ? "HR-Contract" : "Commercial-Div4"],
    pii: "Mask in answers",
    ownerUploads: true,
    profile: c[1] === "Legal" ? "Legal texts" : c[1] === "Operations" ? "Technical manuals" : "Policies and circulars",
    version: "Newest by effective date wins; older kept as superseded",
    sources: [{
      k, name: c[8], path: SEL[c[0]]?.path ?? (k === "sharepoint" ? `sites/${c[1].toLowerCase()} › Documents › Policies` : k === "share" ? c[8].replace("File share ", "") : c[8]),
      sched: SEL[c[0]]?.sched ?? c[5], last: c[6], st: "Healthy", files: c[3],
      perms: k === "sharepoint" || k === "eoffice" ? "Mirrored from source" : k === "share" ? "Mirrored from NTFS groups" : "Collection groups",
    }],
    docs: names.map((n, j) => ({
      n, t: ftype(n), path: (k === "sharepoint" ? "/Documents/Policies/" : "/") + n, ver: j === 4 ? "v1 (replaced)" : `v${String(1 + (j % 3))}`,
      st: st[j] ?? "Indexed", eff: ["1 Apr 2024", "12 Mar 2025", "3 Jun 2024", "1 Apr 2025", "1 Jan 2019", "Today", "Today", "Dec 9"][j] ?? "2024",
      pages: 4 + ((j * 13) % 90), qual: [99, 98, 97, 100, 91, 96, 94, 0][j] ?? 97, tbls: [3, 0, 1, 6, 2, 0, 1, 0][j] ?? 0,
      by: j === 5 ? "u1" : "", note: st[j] === "Held" ? "14 phone numbers, 6 Aadhaar numbers" : st[j] === "Failed" ? "Password-protected PDF" : st[j] === "Needs review" ? "Added by an assistant owner" : "",
    })),
    syncs: [[c[6], c[8].split(" ·")[0] ?? c[8], 3, 5, 0, 1, "4 min"], ["Yesterday", c[8].split(" ·")[0] ?? c[8], 0, 2, 1, 0, "3 min"], ["2 days ago", c[8].split(" ·")[0] ?? c[8], 7, 1, 0, 0, "6 min"]],
    used: [],
    q: {
      clean: [97.8, 99.1, 95.4, 98.6, 99.4, 96.2, 93.8, 97.0][i] ?? 97, tables: [94, 98, 90, 96, 100, 92, 88, 95][i] ?? 94, labelled: [99, 100, 97, 99, 100, 98, 96, 98][i] ?? 98,
      scripts: i === 0 ? ["English", "Bengali", "Handwritten notes"] : i === 3 ? ["English", "Hindi"] : ["English", "Bengali"], pages: c[3] * 18,
      low: [[names[4] ?? names[0] ?? "", "pp. 3, 7, 12", "Faded photocopy", "Re-scan"], [names[2] ?? names[0] ?? "", "p. 9", "Table split across pages", "Re-read as table"], [names[6] ?? names[1] ?? "", "pp. 1–2", "Handwritten margin notes", "Accept as is"]],
    },
    ing: null,
  };
  metas.set(c, m);
  return m;
}

// ---- first read: progress follows the clock, so polling the collection shows it moving
const READ_MS = 8000;
const NEW_DOCS = ["Circular COM-2026-118.pdf", "Office order OO-44-2026.pdf", "Reading cycle schedule 2027.xlsx", "Circular COM-2026-097.pdf", "Circular COM-2025-311.pdf", "Field staff list – Division 4.xlsx", "Spot billing SOP v3.pdf"];
function firstRead(c: CollectionTuple, m: Meta) {
  const g = m.ing;
  if (!g) return null;
  const f = Math.min(1, (Date.now() - g.started) / READ_MS);
  const at = (lag: number) => Math.round(g.total * Math.max(0, Math.min(1, f * 1.25 - lag)));
  const found = at(0), down = at(0.08), read = at(0.16), chk = at(0.22);
  const idx = f >= 1 ? g.total : at(0.25);
  const want = Math.min(NEW_DOCS.length, Math.ceil((idx / Math.max(1, g.total)) * NEW_DOCS.length));
  while (m.docs.length < want) {
    const j = m.docs.length;
    const n = NEW_DOCS[j] ?? "";
    m.docs.push({ n, t: ftype(n), path: `/${n}`, ver: "v1", st: j === 5 ? "Held" : "Indexed", eff: ["2 Dec 2026", "28 Nov 2026", "1 Jan 2027", "14 Oct 2026", "3 Mar 2025", "Today", "1 Dec 2026"][j] ?? "Today", pages: 3 + j * 7, qual: [99, 98, 100, 97, 92, 100, 96][j] ?? 97, tbls: [1, 0, 4, 0, 2, 3, 1][j] ?? 0, by: "", note: j === 5 ? "412 phone numbers" : "" });
    if (j === 4) m.q.low.push([n, "p. 4", "Faded photocopy", "Re-scan"]);
  }
  const held = Math.round(chk * 0.012), failed = Math.round(read * 0.004);
  if (f >= 1) {
    m.ing = null;
    c[6] = "Just now";
    c[7] = 100;
    c[4] = Math.round(g.total * 58);
    for (const s of m.sources) { s.st = "Healthy"; s.last = "Just now"; }
    m.syncs.unshift(["Just now", "First read", g.total - failed - held, 0, 0, failed, "3 min"]);
    return null;
  }
  return {
    pct: Math.round((idx / Math.max(1, g.total)) * 100), total: g.total,
    stages: [{ label: "Found", count: found }, { label: "Copied", count: down }, { label: "Read by Lens", count: read }, { label: "Checked", count: chk }, { label: "Indexed", count: idx }],
    clean: read ? `${(97.2 + (read % 7) / 10).toFixed(1)}%` : "—", tables: Math.round(read * 0.4), lowPages: Math.round(read * 0.006), held, failed,
  };
}
const startRead = (m: Meta, total: number) => { m.ing = { started: Date.now(), total: Math.max(1, total) }; };

const PATHS: Record<SourceKind, string> = { sharepoint: "Regulatory cell › Documents", gdrive: "Regional Offices › Circle 2", share: "\\\\fs01\\regulatory\\orders", eoffice: "Office orders", web: "commission.example.gov.in/orders", upload: "Uploaded files", dms: "Contracts › EPC", snow: "HR service desk", other: "" };

function src(m: Meta, idx: string | undefined): Src {
  const s = m.sources[Number(idx)];
  if (!s) throw new Problem(404, "not_found", "No such source.");
  return s;
}
function doc(m: Meta, idx: string | undefined): Doc {
  const d = m.docs[Number(idx)];
  if (!d) throw new Problem(404, "not_found", "No such document.");
  return d;
}

export const knowledgeHandlers: Record<string, Computed> = {
  "knowledge.testCollectionSource": (ctx): SourceTestResult => {
    const b = bodyOf<SourceTest>(ctx);
    const kind = b.kind ?? "other";
    if (kind !== "upload" && kind !== "other" && !ksOn(kind)) return { ok: false, message: `${LABEL[kind][0]} isn’t connected yet. Connect it once in Knowledge › Sources.`, files: 0 };
    if (!(b.path ?? "").trim()) throw new Problem(422, "path_required", "Say where the documents are.");
    const f = FOUND[kind];
    if (!f) throw new Problem(422, "not_testable", "Uploads need no test.");
    return { ok: true, message: f[1], files: f[0] };
  },
  "knowledge.connectGoogleDrive": (ctx) => {
    const b = bodyOf<DriveConnect>(ctx);
    if (!(b.domain ?? "").trim() || !(b.adminEmail ?? "").trim()) throw new Problem(422, "fields_required", "Give the Workspace domain and the admin to act as.");
    const g = ksrc().gdrive;
    if (g && !g.on) Object.assign(g, { on: true, acct: `Service account · ${b.adminEmail ?? ""}`, idn: `Workspace ${b.domain ?? ""}`, scope: "drive.readonly", rot: "Stored in the secrets vault · changed today", test: `Just now · ${KS_TEST.gdrive}` });
    return ok("Google Drive connected for the organisation");
  },
  "knowledge.listKnowledgeSources": (): KnowledgeSourcesView => {
    const colls = (k: string) => ksColls(k).map(([c, i]) => ({ id: String(i), name: c[0], documents: c[3] }));
    const shown = KS_KINDS.filter((k) => ksrc()[k]?.on || ksColls(k).length);
    const items: KnowledgeSource[] = shown.map((k) => {
      const s = ksrc()[k] as KSrc;
      return { kind: k, name: KS_NAMES[k], about: KS_ABOUT[k], connected: s.on, readsWith: s.on ? s.acct : "", account: s.idn, scope: s.scope, readsPermissions: s.on && s.perms, credentials: s.rot ? `In the secrets vault · ${s.rot}` : "—", lastTest: s.test || "—", collections: colls(k) };
    });
    items.push({ kind: "upload", name: KS_NAMES.upload, about: "Files people upload, stored in Utinix in your data centre.", connected: true, readsWith: "Built in · no sign-in", account: "", scope: "", readsPermissions: false, credentials: "Stored in Utinix, in your data centre", lastTest: "—", collections: colls("upload") });
    return { items, available: KS_KINDS.filter((k) => !ksrc()[k]?.on).map((k) => ({ kind: k, name: KS_NAMES[k], about: KS_ABOUT[k] })) };
  },
  "knowledge.testKnowledgeSource": (ctx): SourceTestResult => {
    const k = ksKind(ctx.params.kind);
    const b = bodyOf<Partial<KnowledgeSourceConnect>>(ctx);
    const saved = ksrc()[k]?.on;
    if (!saved && k !== "web" && !(b.account ?? "").trim()) throw new Problem(422, "account_required", "Fill in the account details first.");
    const needsUrl = k === "eoffice" || k === "dms" || k === "snow" || k === "web";
    if (needsUrl && b.address !== undefined && !/^https:\/\//.test(b.address.trim())) throw new Problem(422, "address", "Give an https address inside your network.");
    const msg = `${KS_TEST[k]}${k !== "web" && b.readPermissions === false ? " · permissions will not be read" : ""}`;
    if (saved && ksrc()[k]) (ksrc()[k] as KSrc).test = `Just now · ${KS_TEST[k]}`;
    return { ok: true, message: msg, files: 0 };
  },
  "knowledge.connectKnowledgeSource": (ctx) => {
    const k = ksKind(ctx.params.kind);
    const b = bodyOf<Partial<KnowledgeSourceConnect>>(ctx);
    const s = (ksrc()[k] ??= { on: false, acct: "", idn: "", scope: "", perms: true, rot: "", test: "" });
    const again = s.on;
    const account = (b.account ?? "").trim();
    if (k !== "web" && !account) throw new Problem(422, "account_required", "Fill in the account details first.");
    // The secret is handed to the secrets vault; the mock keeps nothing of it.
    Object.assign(s, {
      on: true,
      acct: k === "web" && !account ? "No sign-in (public pages)" : account,
      idn: s.idn || `${KS_NAMES[k]} account`,
      scope: s.scope || (k === "web" ? (b.address ?? "").replace(/^https?:\/\//, "").split("/")[0] ?? "" : "Read only"),
      perms: k === "web" ? false : b.readPermissions !== false,
      rot: "Stored in the secrets vault · changed today",
      test: `Just now · ${KS_TEST[k]}`,
    });
    return ok(`${KS_NAMES[k]} ${again ? "sign-in changed" : "connected"} · credentials stored in the secrets vault`);
  },
  "knowledge.disconnectKnowledgeSource": (ctx) => {
    const k = ksKind(ctx.params.kind);
    const s = ksrc()[k];
    if (!s?.on) throw new Problem(409, "not_connected", `${KS_NAMES[k]} isn’t connected.`);
    s.on = false;
    const L = ksColls(k);
    for (const [c, i] of L) for (const x of meta(c, i).sources) if (x.k === k) x.st = "Paused";
    return ok(`${KS_NAMES[k]} disconnected · ${String(L.length)} collection${L.length === 1 ? "" : "s"} paused syncing`);
  },
  "knowledge.updateCollection": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const m = meta(c, i);
    const b = bodyOf<CollectionUpdate>(ctx);
    if (b.access !== undefined) m.perm = b.access;
    if (b.pii !== undefined) m.pii = b.pii;
    if (b.ownerUploads !== undefined) m.ownerUploads = b.ownerUploads;
    if (b.profile !== undefined) m.profile = b.profile;
    if (b.refresh !== undefined) c[5] = b.refresh;
    return ok(b.access !== undefined ? "Access rule saved · re-checking documents" : b.profile !== undefined ? "Saved · re-read scheduled tonight" : "Saved");
  },
  "knowledge.deleteCollection": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    D.collections.splice(i, 1);
    metas.delete(c);
    return ok("Collection deleted");
  },
  "knowledge.syncCollection": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const m = meta(c, i);
    if (firstRead(c, m)) throw new Problem(409, "reading", "The first read is still running.");
    m.syncs.unshift(["Just now", (m.sources[0]?.name ?? "").split(" ·")[0] ?? "", 2, 4, 0, 0, "1 min"]);
    for (const s of m.sources) if (s.k !== "upload") s.last = "Just now";
    c[6] = "Just now";
    return ok("Sync done · 2 added, 4 changed");
  },
  "knowledge.syncCollectionSource": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const m = meta(c, i);
    const s = src(m, ctx.params.sourceIndex);
    if (s.st === "Paused") throw new Problem(409, "paused", "Resume syncing first.");
    s.last = "Just now";
    m.syncs.unshift(["Just now", s.name.split(" ·")[0] ?? s.name, 1, 3, 0, 0, "1 min"]);
    return ok("Sync done · 1 added, 3 changed");
  },
  "knowledge.documentAction": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const m = meta(c, i);
    const d = doc(m, ctx.params.docIndex);
    const a = bodyOf<DocumentAction>(ctx).action;
    if (a === "reject") { m.docs.splice(m.docs.indexOf(d), 1); return ok("Removed · the person who added it is told"); }
    if (a === "mask") { d.st = "Indexed"; d.note = "Personal data masked"; return ok("Masked and indexed"); }
    if (a === "supersede") { d.st = "Superseded"; return ok("Marked superseded · answers use the newer version"); }
    if (a === "reread") return ok("Re-read queued");
    if (a === "approve") { d.st = "Indexed"; d.note = `Approved by ${D.me.name}`; return ok("Approved · now searchable"); }
    throw new Problem(422, "invalid_action", "Unknown action.");
  },
  "knowledge.addCollectionSource": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const m = meta(c, i);
    const kind = bodyOf<SourceAdd>(ctx).kind ?? "other";
    if (kind === "gdrive" && !driveOn()) throw new Problem(409, "not_connected", "Connect Google Drive first.");
    const f = FOUND[kind];
    if (!f) throw new Problem(422, "invalid_kind", "Upload files instead.");
    m.sources.push({ k: kind, name: LABEL[kind][0], path: PATHS[kind], sched: "Daily 02:00", last: "Reading now", st: "First read", files: f[0], perms: kind === "web" ? "Collection groups" : "Mirrored from source" });
    c[3] += f[0];
    startRead(m, f[0]);
    return ok(`${LABEL[kind][0]} added · reading new files`);
  },
  "knowledge.updateCollectionSource": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const s = src(meta(c, i), ctx.params.sourceIndex);
    const b = bodyOf<SourceUpdate>(ctx);
    if (b.paused !== undefined) { s.st = b.paused ? "Paused" : "Healthy"; return ok(b.paused ? "Syncing paused" : "Syncing resumed"); }
    if (b.path !== undefined) s.path = b.path;
    if (b.schedule !== undefined) s.sched = b.schedule;
    return ok("Source updated · changes apply at the next sync");
  },
  "knowledge.removeCollectionSource": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const m = meta(c, i);
    const s = src(m, ctx.params.sourceIndex);
    m.sources.splice(m.sources.indexOf(s), 1);
    return ok("Source removed");
  },
  "knowledge.qualityAction": (ctx) => {
    const [c, i] = col(ctx.params.collectionId);
    const m = meta(c, i);
    const k = Number(ctx.params.itemIndex);
    const x = m.q.low[k];
    if (!x) throw new Problem(404, "not_found", "No such page.");
    m.q.low.splice(k, 1);
    return ok(bodyOf<QualityAction>(ctx).action === "accept" ? "Accepted as is" : x[3] === "Re-scan" ? "Re-scan requested from the source owner" : "Re-reading those pages with a table profile");
  },
};
