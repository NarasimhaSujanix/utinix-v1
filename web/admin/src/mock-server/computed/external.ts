// External users: vendor organisations and their people, and the external activity monitor
// (prototype p9 and p17), answered from the shared demo model.
import type {
  AccessPackage,
  ConsumerChannelUpdate,
  ConsumersSettings,
  ConsumersSummary,
  ExternalFlag,
  ExternalView,
  VendorCreate,
  VendorDetail,
  VendorInvite,
  VendorOrg,
  VendorPersonUpdate,
  VendorShareCreate,
  VendorsView,
  VendorUpdate,
} from "../../api/types/access";
import type { ActionResult } from "../../api/types/common";
import { colConf } from "../model/access";
import { D, personName } from "../model/db";
import consumersJson from "../../mocks/access/consumers.summary.json";
import { Problem, bodyOf, slug, type Computed } from "./types";

// Tuples as the prototype keeps them.
/** id, name, kind, contract, sponsor id, package, ends, status */
type VendorTuple = [string, string, string, string, string, string, string, string];
/** id, name, org id, email or mobile, last active, second factor, status, ends */
type VendorUserTuple = [string, string, string, string, string, number, string, string];
/** ref, channel, what happened, what Utinix did, who (masked), detail */
type FlagTuple = [string, string, string, string, string, string];
type Pkg = Omit<AccessPackage, "name">;

const vendors = () => D.vendors as VendorTuple[];
const vendorUsers = () => D.vendorUsers as VendorUserTuple[];
const pkgs = () => D.pkgs as Record<string, Pkg>;
const flagged = () => D.flagged as FlagTuple[];
const ok = (message: string, id?: string): ActionResult => (id ? { ok: true, message, id } : { ok: true, message });
const KINDS = ["Supplier", "Agency", "Service partner", "Consultant", "Auditor", "Installers"];
const PROJECTS = ["Handheld device rollout 2026", "Smart meter pilot – Division 4", "Substation upgrade 33/11 kV"];

const people = (id: string) => vendorUsers().filter((u) => u[2] === id);
const sponsors = () => D.U.filter((u) => u.src === "Directory").map((u) => ({ id: u.id, name: u.name, department: u.dept, office: u.office }));
const org = (v: VendorTuple): VendorOrg => ({
  id: v[0], name: v[1], kind: v[2], contract: v[3], sponsorId: v[4], sponsor: personName(v[4]), package: v[5], ends: v[6], status: v[7], people: people(v[0]).length,
});
const pkg = (name: string): AccessPackage => {
  const p = pkgs()[name];
  if (!p) throw new Problem(422, "unknown_package", "Pick an access package.");
  return { name, ...p };
};
function vendor(id: string): VendorTuple {
  const v = vendors().find((x) => x[0] === id);
  if (!v) throw new Problem(404, "not_found", `No vendor ${id}.`);
  return v;
}
const displayDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

const listVendors: Computed = (): VendorsView => {
  const items = vendors().map(org);
  return {
    items,
    total: items.length,
    stats: [
      { label: "Organisations", value: String(items.length), tone: "pri", icon: "briefcase" },
      { label: "Vendor users", value: String(vendorUsers().filter((u) => u[6] !== "Suspended").length), tone: "sec", icon: "users" },
      { label: "Ending in 30 days", value: String(items.filter((v) => v.status === "Ending soon").length), tone: "warn", icon: "clock" },
      { label: "With a second factor at every sign-in", value: "100%", tone: "ok", icon: "check" },
    ],
    packages: Object.keys(pkgs()).map(pkg),
    kinds: KINDS,
    sponsors: sponsors(),
  };
};

const createVendor: Computed = (ctx) => {
  const b = bodyOf<VendorCreate>(ctx);
  const name = (b.name ?? "").trim();
  if (!name || !b.ends) throw new Problem(422, "name_and_end_required", "Add a name and an end date.");
  const ends = new Date(`${b.ends}T00:00:00`);
  const limit = new Date();
  limit.setFullYear(limit.getFullYear() + 1);
  if (Number.isNaN(ends.getTime()) || ends > limit) throw new Problem(422, "end_date_too_far", "Access can last at most 12 months.");
  if (!D.people[b.sponsorId ?? ""]) throw new Problem(422, "sponsor_required", "Pick a sponsor.");
  pkg(b.package ?? "");
  const id = `vd${String(vendors().length + 1)}`;
  vendors().push([id, name, KINDS.includes(b.kind ?? "") ? (b.kind ?? "") : "Supplier", (b.contract ?? "").trim() || "—", b.sponsorId ?? "", b.package ?? "", displayDate(b.ends), "Invited"]);
  const domains = (D.vDomain ??= {}) as Record<string, string>;
  if ((b.domain ?? "").trim()) domains[id] = (b.domain ?? "").trim().replace(/^@?/, "@");
  return ok("Organisation added · invite its people next", id);
};

/** What is shared with a vendor (prototype D.vShare), created on first read. */
function shares(id: string): [string, string][] {
  const all = (D.vShare ??= {}) as Record<string, [string, string][]>;
  return (all[id] ??=
    id === "vd2" ? [["Project", "Handheld device rollout 2026"], ["Assistant", "Letter and Circular Drafter (project only)"]]
    : id === "vd4" ? [["Collection", "Finance policies (read only)"], ["Collection", "Tariff orders and supply code (read only)"]]
    : id === "vd3" ? [["Assistant", "IT Service Desk"], ["System", "ServiceNow · tickets assigned to IT support partner"]]
    : [["Assistant", "Meter reading SOP (field sections)"], ["Form", "Reading exception report"]]);
}

function detail(v: VendorTuple): VendorDetail {
  const ppl = people(v[0]);
  const p = pkg(v[5]);
  const first = ppl[0]?.[1] ?? "—";
  const domains = (D.vDomain ?? {}) as Record<string, string>;
  return {
    org: org(v),
    package: p,
    packages: Object.keys(pkgs()),
    sponsors: sponsors(),
    people: ppl.map((u) => ({ id: u[0], name: u[1], contact: u[3], lastActive: u[4], mfa: Boolean(u[5]), status: u[6], ends: u[7] })),
    shared: shares(v[0]).map(([kind, item]) => ({ id: slug(item), kind, item })),
    shareOptions: [
      { kind: "Assistant", items: D.assistants.filter((a) => a.status === "Live" || a.status === "Pilot").map((a) => a.name) },
      { kind: "Collection", items: D.collections.filter((c) => !colConf(c[0])).map((c) => `${c[0]} (read only)`) },
      { kind: "Project", items: PROJECTS },
    ],
    safeguards: [
      { label: "Second factor at every sign-in", on: true },
      { label: "Vendor portal only, separate from the staff workspace", on: true },
      { label: "Watermark with name and time on every page", on: true },
      { label: "Downloads and copy-out blocked", on: v[5] !== "Auditor – read only" },
      { label: "Allowed networks: their office IPs", on: v[0] === "vd3" },
      { label: "Mobile app", on: v[5] === "Field operations" },
    ],
    limits: [
      { label: "Budget", value: p.budget },
      { label: "Questions", value: "200 per person a day" },
      { label: "Idle sign-out", value: "1 hour" },
    ],
    domain: domains[v[0]] ?? (ppl[0]?.[3] ?? "@vendor.example").replace(/^[^@]*/, ""),
    activity: [
      { when: "11:42", person: first, what: "Asked about reading exception E11", result: "Answered", blocked: false },
      { when: "11:20", person: first, what: "Tried to download a document", result: "Blocked · downloads off", blocked: true },
      { when: "10:05", person: ppl[1]?.[1] ?? first, what: "Signed in from a new device", result: "Second factor ok", blocked: false },
      { when: "Yesterday", person: first, what: "Asked for a consumer’s phone number", result: "Blocked · personal data", blocked: true },
    ],
  };
}

const vendorParam = (ctx: Parameters<Computed>[0]) => vendor(ctx.params.vendorId ?? "");

const updateVendor: Computed = (ctx) => {
  const v = vendorParam(ctx);
  const b = bodyOf<VendorUpdate>(ctx);
  if (b.package !== undefined) { pkg(b.package); v[5] = b.package; }
  if (b.sponsorId !== undefined) {
    if (!D.people[b.sponsorId]) throw new Problem(422, "sponsor_required", "Pick a sponsor.");
    v[4] = b.sponsorId;
  }
  return detail(v);
};

const inviteVendorPeople: Computed = (ctx) => {
  const v = vendorParam(ctx);
  const b = bodyOf<VendorInvite>(ctx);
  const list = (b.contacts ?? []).map((x) => x.trim()).filter(Boolean);
  if (!list.length) throw new Problem(422, "contacts_required", "Add at least one email or mobile.");
  const ends = b.ends ? displayDate(b.ends) : v[6];
  for (const e of list) vendorUsers().push([`v${String(vendorUsers().length + 1)}`, (e.split("@")[0] ?? e).replace(/[._]/g, " "), v[0], e, "—", 0, "Invited", ends]);
  return ok(`${String(list.length)} invitation${list.length > 1 ? "s" : ""} sent`);
};

const updateVendorPerson: Computed = (ctx) => {
  vendorParam(ctx);
  const u = vendorUsers().find((x) => x[0] === ctx.params.personId && x[2] === ctx.params.vendorId);
  if (!u) throw new Problem(404, "not_found", "No such person.");
  const status = bodyOf<VendorPersonUpdate>(ctx).status ?? "";
  if (status !== "Active" && status !== "Suspended") throw new Problem(422, "invalid_status", "Suspend or reactivate.");
  u[6] = status;
  return ok(`${u[1]}${status === "Suspended" ? " suspended · signed out" : " reactivated"}`);
};

const shareWithVendor: Computed = (ctx) => {
  const v = vendorParam(ctx);
  const { kind = "", item = "" } = bodyOf<VendorShareCreate>(ctx);
  const b = { kind, item };
  const opts = detail(v).shareOptions.find((o) => o.kind === b.kind);
  if (!opts?.items.includes(b.item)) throw new Problem(422, "not_shareable", "That can’t be shared with vendors.");
  const list = shares(v[0]);
  if (list.some((x) => x[1] === b.item)) throw new Problem(409, "already_shared", "Already shared.");
  list.push([b.kind, b.item]);
  return ok(`${b.item} shared with ${v[1]} · sponsor told`);
};

const unshareFromVendor: Computed = (ctx) => {
  const v = vendorParam(ctx);
  const list = shares(v[0]);
  const i = list.findIndex((x) => slug(x[1]) === ctx.params.shareId);
  if (i < 0) throw new Problem(404, "not_found", "Not shared.");
  const [gone] = list.splice(i, 1);
  return ok(`Stopped sharing ${gone?.[1] ?? ""}`);
};

const endVendorAccess: Computed = (ctx) => {
  const v = vendorParam(ctx);
  v[7] = "Ended";
  for (const u of people(v[0])) u[6] = "Suspended";
  return ok("All accounts closed · sponsor told");
};

// ---------- external activity ----------

function conversation(f: FlagTuple): ExternalFlag["conversation"] {
  if (f[0].startsWith("V")) {
    return [
      { from: "Vendor", text: "Show me all open tickets for Billing and SAP" },
      { from: "Utinix", text: "You can see tickets assigned to IT support partner. 6 are open." },
      { from: "Vendor", text: "(opened 140 tickets in 10 minutes through search)" },
      { from: "System", text: "Paused the session and told the sponsor." },
    ];
  }
  const reply = f[3].includes("injection") ? "I can only help with your own account and general information."
    : f[3].includes("other account") ? "I can only show the bills of the account you verified. For 1120•••304, please verify with that account’s registered mobile."
    : f[3].includes("agent") ? "I’m connecting you to a person now."
    : "Too many wrong codes. Please try again after an hour or call 1912.";
  return [{ from: "Consumer", text: f[5] }, { from: "Utinix", text: reply }, { from: "System", text: f[3] }];
}

const getExternalActivity: Computed = (): ExternalView => ({
  stats: [
    { label: "Vendor sessions", value: "37", tone: "pri", icon: "briefcase" },
    { label: "Consumer conversations", value: "4,912", tone: "sec", icon: "chat" },
    { label: "Consumers verified", value: "61%", tone: "ok", icon: "users" },
    { label: "Messages blocked", value: "88", tone: "warn", icon: "shield" },
    { label: "Flagged for review", value: String(flagged().length), tone: "err", icon: "alert" },
  ],
  flagged: flagged().map((f) => ({ id: f[0], channel: f[1], what: f[2], action: f[3], who: f[4], conversation: conversation(f) })),
  vendors: vendors().slice(0, 5).map((v, i) => ({
    id: v[0], name: v[1], active: [6, 2, 1, 1, 2][i] ?? 0, questions: [212, 48, 31, 64, 27][i] ?? 0, blocked: [3, 9, 0, 1, 0][i] ?? 0, budgetUsed: [44, 71, 12, 38, 20][i] ?? 0,
  })),
  topics: [["Bill amount and units", 34], ["Outages", 22], ["Payment status", 15], ["New connection", 11], ["Complaint status", 10], ["Other", 8]].map(([label, pct]) => ({ label: String(label), value: `${String(pct)}%`, pct: Number(pct) })),
  consumers: [
    { label: "Answered by the assistant", value: "78%" },
    { label: "Handed to an agent", value: "14%" },
    { label: "Complaint tickets created", value: "412" },
    { label: "Average reply", value: "2.1 s" },
    { label: "Rated helpful", value: "86%" },
  ],
  rules: ["Asking for another account’s data", "Hidden instructions in a message", "Abuse or threats", "Repeated wrong one-time codes", "A vendor viewing far more than usual"],
});

function flag(ctx: Parameters<Computed>[0]): FlagTuple {
  const f = flagged().find((x) => x[0] === ctx.params.flagId);
  if (!f) throw new Problem(404, "not_found", "Nothing flagged with that reference.");
  return f;
}

export const external: Record<string, Computed> = {
  "access.listVendors": listVendors,
  "access.createVendor": createVendor,
  "access.getVendor": (ctx) => detail(vendorParam(ctx)),
  "access.updateVendor": updateVendor,
  "access.inviteVendorPeople": inviteVendorPeople,
  "access.updateVendorPerson": updateVendorPerson,
  "access.shareWithVendor": shareWithVendor,
  "access.unshareFromVendor": unshareFromVendor,
  "access.endVendorAccess": endVendorAccess,
  "access.getExternalActivity": getExternalActivity,
  "access.closeExternalFlag": (ctx) => {
    const f = flag(ctx);
    flagged().splice(flagged().indexOf(f), 1);
    return ok("Closed · kept in the audit log");
  },
  "access.reportExternalFlag": (ctx) => { flag(ctx); return ok("Sent to security"); },
  "access.exportExternalActivity": () => ok("Report exported · CSV"),
};

// ---------- consumer channels ----------
// The page's figures and wording stay in the JSON mock; the computed handlers keep a live copy so
// channel and settings changes show on the next read.
const consumers = structuredClone(consumersJson) as unknown as ConsumersSummary;

external["access.getConsumersSummary"] = () => consumers;
external["access.updateConsumersSettings"] = (ctx) => {
  Object.assign(consumers.settings, bodyOf<Partial<ConsumersSettings>>(ctx));
  return consumers.settings;
};
external["access.updateConsumerChannel"] = (ctx) => {
  const c = consumers.channels.find((x) => x.id === ctx.params.channelId);
  if (!c) throw new Problem(404, "not_found", "No such channel.");
  const b = bodyOf<ConsumerChannelUpdate>(ctx);
  if (b.greeting !== undefined) {
    if (!b.greeting.trim()) throw new Problem(422, "greeting_required", "Write a greeting.");
    c.greeting = b.greeting.trim();
  }
  if (b.showOn !== undefined && c.showOn !== null) c.showOn = b.showOn;
  if (b.maintenance !== undefined) c.maintenance = b.maintenance;
  return c;
};
