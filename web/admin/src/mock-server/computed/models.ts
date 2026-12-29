// Models & GPUs (prototype p2, p21): the model register, origin policy, GPU pools, the capacity
// planner and adapters, answered from the shared demo model. All of it is view only: the platform,
// infrastructure and ML teams change models, GPUs and training jobs under the change process.
import type { ActionResult } from "../../api/types/common";
import type { AdapterJobRow, AdapterRow, AdapterSource, AdaptersView, CapacityPlan, ModelDetail, ModelRow, ModelsView, OriginPolicy, PoolDetail, PoolRow, ServingView } from "../../api/types/models";
import { D } from "../model/db";
import { Problem, slug, type Computed } from "./types";

/** tier, usedFor, size, version, licence, status, approved, servedOn, origin, checksum */
type ModelTuple = [string, string, string, string, string, string, string, string, string, string];
/** name, hardware, serving, gpu %, memory %, queue, tokens/s, health, profile */
type PoolTuple = [string, string, string, number, number, number, number, string, string];
/** name, primary, fallback, use, share */
type RouteTuple = [string, string, string, string, number];

const models = () => D.models as ModelTuple[];
const pools = () => D.pools as PoolTuple[];
const ok = (message: string): ActionResult => ({ ok: true, message });

const modelId = (m: ModelTuple) => slug(`${m[0]} ${m[3]}`);
const modelRow = (m: ModelTuple): ModelRow => ({ id: modelId(m), tier: m[0], usedFor: m[1], size: m[2], version: m[3], licence: m[4], checksum: m[9], approved: m[6], status: m[5], servedOn: m[7], origin: m[8] });

function model(id: string | undefined): ModelTuple {
  const m = models().find((x) => modelId(x) === id);
  if (!m) throw new Problem(404, "not_found", "No such model.");
  return m;
}

const listModels: Computed = (): ModelsView => ({
  stats: [
    { label: "Models approved", value: String(models().filter((m) => m[5] === "Approved").length), tone: "pri", icon: "layers" },
    { label: "In review in staging", value: String(models().filter((m) => m[5] === "In review").length), tone: "warn", icon: "clock" },
    { label: "Origins only", value: "India-approved", tone: "sec", icon: "globe" },
    { label: "Last approval", value: "Nov 2", tone: "ok", icon: "check" },
  ],
  items: models().map(modelRow),
});

const REVIEW_STEPS: [string, string][] = [
  ["Package signed and scanned", "Done"],
  ["Loaded in staging", "Done"],
  ["Proof suite (1,674 tests)", "In progress"],
  ["Canary for IT-Platform group (5%)", "Running"],
  ["Two approvers", "Pending review"],
];

const getModel: Computed = (ctx): ModelDetail => {
  const m = model(ctx.params.modelId);
  const review = m[5] === "In review";
  return {
    model: modelRow(m),
    review: review ? REVIEW_STEPS.map(([step, status]) => ({ step, status })) : null,
    record: review ? null : { requestedBy: "Rahul Verma", proofRun: "Passed all gates", approved: `${m[6]} · two approvers` },
    routes: (D.routes as RouteTuple[]).filter((r) => r[1].startsWith(m[0]) || r[2].startsWith(m[0])).map((r) => ({ route: r[0], role: r[1].startsWith(m[0]) ? "Primary" : "Fallback" })),
    benchmarks: [
      { label: "Tariff and supply code Q&A", value: "93%", pct: 93 },
      { label: "HR rule Q&A", value: "95%", pct: 95 },
      { label: "Bengali and Hindi answers", value: "88%", pct: 88 },
      { label: "Refuses when documents are silent", value: "96%", pct: 96 },
    ],
  };
};

const origin: OriginPolicy = {
  approvedOnly: true,
  signedPackages: true,
  retestOnUpgrade: true,
  origins: [
    { id: "india", origin: "India", policy: "Allow", models: 1 },
    { id: "approved", origin: "Countries on the approved list", policy: "Allow", models: 6 },
    { id: "restricted", origin: "Countries on the restricted list", policy: "Deny", models: 0 },
    { id: "unknown", origin: "Unknown origin", policy: "Deny", models: 0 },
  ],
};

const poolRow = (p: PoolTuple): PoolRow => ({ id: slug(p[0]), name: p[0], hardware: p[1], serving: p[2], gpuUse: p[3], memory: p[4], queue: p[5], tokensPerSecond: p[6], health: p[7], profile: p[8], note: null });

function pool(id: string | undefined): PoolTuple {
  const p = pools().find((x) => slug(x[0]) === id);
  if (!p) throw new Problem(404, "not_found", "No such pool.");
  return p;
}

const getServing: Computed = (): ServingView => {
  const live = pools().filter((p) => p[7] !== "Standby");
  const gpus = live.reduce((n, p) => n + Number(p[1].split(" ")[0]), 0);
  const standby = pools().filter((p) => p[7] === "Standby").reduce((n, p) => n + Number(p[1].split(" ")[0]), 0);
  return {
    stats: [
      { label: `GPUs serving (+${String(standby)} standby)`, value: String(gpus), tone: "pri", icon: "server" },
      { label: "Tokens per second now", value: live.reduce((n, p) => n + p[6], 0).toLocaleString("en-IN"), tone: "sec", icon: "zap" },
      { label: "p95 time to first word", value: "1.8 s", tone: "ok", icon: "clock" },
      { label: "Pool above 85%", value: String(live.filter((p) => p[3] > 85).length), tone: "warn", icon: "alert" },
    ],
    pools: pools().map(poolRow),
  };
};

const getPool: Computed = (ctx): PoolDetail => {
  const p = pool(ctx.params.poolId);
  const n = Number(p[1].split(" ")[0]);
  const clamp = (v: number) => Math.max(5, Math.min(100, v));
  return {
    pool: poolRow(p),
    gpus: Array.from({ length: n }, (_, i) => ({ id: `gpu${String(i)}`, use: Math.min(100, Math.max(0, p[3] - 8 + i * 5)) })),
    busy: { labels: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], values: p[3] ? [-20, -12, -4, 3, -2, -15, -25].map((d) => clamp(p[3] + d)) : [3, 2, 4, 3, 2, 3, 2], unit: "% GPU use at peak" },
    note: p[3] > 85 ? "Above 85% at peak. Your infrastructure team has been alerted." : "Within normal range.",
  };
};

const planCapacity: Computed = (ctx): CapacityPlan => {
  const num = (k: string, d: number) => {
    const v = Number(ctx.query.get(k) ?? d);
    return Number.isFinite(v) ? v : d;
  };
  const users = num("users", 1200);
  const reason = num("reasonShare", 60);
  const voice = num("voice", 150);
  const gpus80 = Math.max(2, Math.ceil((users * reason) / 100 / 220));
  const gpus48 = Math.max(2, Math.ceil(users / 900) + Math.ceil(voice / 120));
  return {
    profile: gpus80 + gpus48 <= 6 ? "S" : gpus80 + gpus48 <= 12 ? "M" : "L",
    gpus80,
    gpus48,
    have80: 4,
    have48: 4,
    enough: gpus80 <= 4 && gpus48 <= 4,
    forecast: { labels: ["W1", "W2", "W3", "W4", "W5", "W6", "W7", "W8"], values: [62, 66, 71, 92, 64, 68, 74, 95], unit: "% of capacity" },
  };
};

const ADAPTER_SOURCES: AdapterSource[] = [
  { id: "coll", icon: "book", name: "Knowledge collection", what: "Documents in a collection, chosen by folder, date range and type. Each document becomes a brief → finished-document pair.", goodFor: "Style and formats" },
  { id: "chat", icon: "chat", name: "Approved chat answers", what: "Answers from one assistant that staff rated helpful or reviewers corrected in Quality → Review.", goodFor: "Tone and house formats" },
  { id: "test", icon: "check", name: "Test set", what: "Approved questions and answers from a Quality test set. A share is always held back so the adapter is never tested on what it learned.", goodFor: "Closing a gap a test found" },
  { id: "lens", icon: "eye", name: "Labelled set from Lens", what: "Images or forms labelled and checked by staff in a Lens job.", goodFor: "Recognition (photos, forms)" },
  { id: "file", icon: "upload", name: "Uploaded file", what: "A spreadsheet of input and output pairs, or a zip of images with labels, prepared by the team.", goodFor: "Data prepared elsewhere" },
];

const ADAPTERS: AdapterRow[] = [
  {
    id: "meter", name: "Meter-photo reader", task: "Recognition", base: "Vision v1.2", status: "Approved", date: "Oct 28", owner: "Arjun Kumar",
    gap: { assistant: "Field mobile app · meter readings", finding: "Read accuracy 94.1% on the Meter photos test set (Sep 30), below the 97% target" },
    source: "lens", where: "Lens job “Meter photos Jul–Oct” · all divisions · day and night photos", found: 18000, kept: 17420,
    masked: "Consumer numbers on 2,310 photos blurred", removed: "412 blurred or unreadable photos, 168 duplicates", split: { train: 13936, tune: 1742, heldBack: 1742 }, dataApproved: "Arjun Kumar · Oct 18",
    run: { where: "Pool B · 1 × 48 GB GPU", started: "Oct 22, 23:00", took: "6 h 40 min", when: "Off-peak" },
    results: [{ label: "Read accuracy", before: 94.1, after: 97.3 }, { label: "Correct on night photos", before: 88.0, after: 95.6 }, { label: "Flags unreadable photos", before: 90.2, after: 96.8 }],
    usedBy: [{ name: "Field mobile app", how: "vision route" }, { name: "Invoice Extraction", how: "scans only" }], usedNext: null, rejectedWhy: null, approvers: ["Arjun Kumar", "Rahul Verma"], checksum: "3b1e…9a07",
  },
  {
    id: "bill", name: "Billing-exception summary format", task: "Format", base: "Swift v1.9", status: "Approved", date: "Nov 20", owner: "Priya Sen",
    gap: { assistant: "Bill Explainer", finding: "Followed the exception summary layout in 78% of answers (Proof run, Nov 4)" },
    source: "chat", where: "Bill Explainer · answers rated helpful or corrected by reviewers · Sep 1 – Nov 10", found: 1650, kept: 1410,
    masked: "Names, consumer numbers and phone numbers masked in 1,214 answers", removed: "182 duplicates, 58 answers under 40 words", split: { train: 1128, tune: 141, heldBack: 141 }, dataApproved: "Priya Sen · Nov 12",
    run: { where: "Pool B · 1 × 48 GB GPU", started: "Nov 14, 22:30", took: "1 h 50 min", when: "Off-peak" },
    results: [{ label: "Follows the summary layout", before: 78, after: 96 }, { label: "Correct exception code", before: 91, after: 92 }, { label: "Plain-language score", before: 84, after: 90 }],
    usedBy: [{ name: "Bill Explainer", how: "all answers" }, { name: "Call-Centre Assist", how: "billing questions" }], usedNext: null, rejectedWhy: null, approvers: ["Priya Sen", "Arjun Kumar"], checksum: "d04c…61be",
  },
  {
    id: "circ", name: "Bengali circular style", task: "Style", base: "Swift v1.9", status: "In test", date: "Dec 6", owner: "Ananya Ghosh",
    gap: { assistant: "Letter and Circular Drafter", finding: "Style match 71% against issued Bengali circulars (Proof run, Nov 30)" },
    source: "coll", where: "Commercial circulars › e-Office: Commercial circulars · Bengali · 2019–2026", found: 900, kept: 846,
    masked: "Officer names and phone numbers masked in 312 circulars", removed: "41 duplicates, 13 scanned pages with no text", split: { train: 677, tune: 85, heldBack: 84 }, dataApproved: "Priya Sen · Dec 2",
    run: { where: "Pool B · 1 × 48 GB GPU", started: "Dec 4, 23:15", took: "1 h 05 min", when: "Off-peak" },
    results: [{ label: "Style match", before: 71, after: 82 }, { label: "Correct circular format", before: 86, after: 95 }, { label: "Facts kept from the brief", before: 97, after: 97 }],
    usedBy: [], usedNext: "Letter and Circular Drafter, once approved", rejectedWhy: null, approvers: [], checksum: "9e22…0f4d",
  },
  {
    id: "hr", name: "HR policy tone", task: "Style", base: "Swift v1.9", status: "Rejected", date: "Sep 15", owner: "Imran Sheikh",
    gap: { assistant: "HR Policy Assistant", finding: "Staff said answers felt formal (feedback, Aug)" },
    source: "test", where: "Test set “HR Policy – core” plus an uploaded file of 360 example replies", found: 600, kept: 560,
    masked: "Employee names and staff numbers masked in 88 examples", removed: "40 duplicates", split: { train: 448, tune: 56, heldBack: 56 }, dataApproved: "Imran Sheikh · Sep 6",
    run: { where: "Pool B · 1 × 48 GB GPU", started: "Sep 9, 22:00", took: "55 min", when: "Off-peak" },
    results: [{ label: "Correct answers", before: 93, after: 93 }, { label: "Tone rated friendly", before: 70, after: 74 }, { label: "Cites the rule", before: 98, after: 91 }],
    usedBy: [], usedNext: null, rejectedWhy: "No gain in correctness and fewer citations. The assistant stays on search, with a friendlier instruction instead.", approvers: [], checksum: null,
  },
];

const ADAPTER_JOBS: AdapterJobRow[] = [
  { id: "outage-sms", name: "Outage SMS format (Odia, Bengali, Hindi)", base: "Swift v1.9", source: "file", data: "outage_sms_examples.xlsx · 1,200 pairs", status: "In progress", progress: 62, when: "Pool B · off-peak tonight", owner: "Tapas Dutta" },
  { id: "complaint", name: "Complaint category recognition", base: "Swift v1.9", source: "chat", data: "Complaint Router · reviewer-corrected · 2,900 answers", status: "Queued", progress: 0, when: "After the outage SMS job", owner: "Meera Pillai" },
];

const listAdapters: Computed = (): AdaptersView => ({
  stats: [
    { label: "Adapters in use", value: String(ADAPTERS.filter((a) => a.status === "Approved").length), tone: "ok", icon: "sparkle" },
    { label: "In test or training", value: String(ADAPTERS.filter((a) => a.status === "In test").length + ADAPTER_JOBS.length), tone: "warn", icon: "clock" },
    { label: "GPU time this quarter (off-peak)", value: "11 h", tone: "sec", icon: "server" },
    { label: "Examples left your servers", value: "0", tone: "pri", icon: "lock" },
  ],
  items: ADAPTERS,
  jobs: ADAPTER_JOBS,
  sources: ADAPTER_SOURCES,
});

export const modelHandlers: Record<string, Computed> = {
  "models.listModels": listModels,
  "models.getModel": getModel,
  "models.exportModelRegister": () => ok("Register exported for audit (PDF)"),
  "models.getOriginPolicy": () => origin,
  "models.getServing": getServing,
  "models.getPool": getPool,
  "models.planCapacity": planCapacity,
  "models.listAdapters": listAdapters,
};
