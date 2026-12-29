// Users & access: joiners and leavers, delegations, access reviews, requests, service accounts and
// sign-in conditions (prototype p4, p8, p16, p17), answered from the shared demo model.
import type {
  AccessRequest,
  AccessReview,
  Delegation,
  DelegationCreate,
  DelegationsView,
  Handover,
  LifecycleEvent,
  LifecycleRules,
  LifecycleView,
  RequestDecision,
  ReviewCreate,
  ReviewDecision,
  ReviewItem,
  ReviewsView,
  ServiceAccount,
  ServiceAccountCreate,
  ServiceAccountsView,
  ServiceAccountUpdate,
  SignInCondition,
  SignInConditionSave,
  SignInConditionsView,
} from "../../api/types/access";
import type { ActionResult, ListResponse } from "../../api/types/common";
import { CONNS } from "../model/connectors";
import { D, audOf, db, personName, type Person } from "../model/db";
import { Problem, bodyOf, slug, type Computed } from "./types";

const choice = (u: Person) => ({ id: u.id, name: u.name, department: u.dept, office: u.office });
const directory = () => D.U.filter((u) => u.src === "Directory");
/** "2027-03-01" → "1 Mar", as the prototype shows dates. */
const short = (iso: string) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "—");
const TODAY = "2026-12-20";
const ok = (message: string): ActionResult => ({ ok: true, message });
function table<T>(key: string): T[] {
  const v = D[key];
  if (!Array.isArray(v)) throw new Problem(500, "missing_data", `Demo data ${key} is missing.`);
  return v as T[];
}

// ---------- joiners, movers and leavers ----------

/** [kind, person, change, date, what Utinix does, status] */
type LifeTuple = [string, string, string, string, string, string];
const OWNS: Record<string, { name: string; kind: string }[]> = {
  "Neha Bose": [{ name: "Contracts and PPAs", kind: "Collection" }, { name: "Contract Review Assistant", kind: "Assistant" }, { name: "Legal notice drafter", kind: "Assistant" }],
};
const lifeEvent = (l: LifeTuple): LifecycleEvent => ({
  id: slug(`${l[0]} ${l[1]} ${l[3]}`),
  kind: l[0],
  person: l[1],
  change: l[2],
  date: l[3],
  action: l[4],
  status: l[5],
  owns: l[5] === "Needs action" ? (OWNS[l[1]] ?? [{ name: "Exception queue triage", kind: "Agent" }]) : [],
});
const rules = () => D.lifeRules as LifecycleRules;

const getLifecycle: Computed = (): LifecycleView => {
  const life = table<LifeTuple>("life");
  const items = life.map(lifeEvent);
  return {
    items,
    total: items.length,
    stats: [
      { label: "Joiners next 30 days", value: String(life.filter((l) => l[0] === "Joiner").length), tone: "ok", icon: "plus" },
      { label: "Transfers", value: String(life.filter((l) => l[0] === "Mover" && l[5] !== "Done").length), tone: "sec", icon: "retry" },
      { label: "Leaving or ending", value: String(life.filter((l) => /Leaver|Contract/.test(l[0]) && l[5] !== "Done").length), tone: "warn", icon: "out" },
      { label: "Need a handover", value: String(life.filter((l) => l[5] === "Needs action").length), tone: "err", icon: "alert" },
    ],
    rules: rules(),
    options: {
      joiner: ["On the joining date", "When the directory account is created", "After their manager confirms"],
      mover: ["Immediately", "After a 7-day overlap", "After a 30-day overlap"],
      leaver: ["Immediately when HR records it", "At the end of the last working day", "When the directory account is disabled"],
      local: ["Closed on the end date", "Suspended on the end date, closed 30 days later"],
    },
    people: directory().map(choice),
  };
};

const updateLifecycleRules: Computed = (ctx) => {
  const b = bodyOf<LifecycleRules>(ctx);
  const r = rules();
  const num = (v: unknown, lo: number, hi: number, dflt: number) => (typeof v === "number" && v >= lo && v <= hi ? Math.round(v) : dflt);
  Object.assign(r, {
    joiner: b.joiner ?? r.joiner,
    mover: b.mover ?? r.mover,
    leaver: b.leaver ?? r.leaver,
    local: b.local ?? r.local,
    hand: num(b.hand, 1, 60, 14),
    warn: num(b.warn, 1, 90, 30),
    unused: num(b.unused, 30, 365, 90),
  });
  return r;
};

const handOver: Computed = (ctx) => {
  const l = table<LifeTuple>("life").find((x) => lifeEvent(x).id === ctx.params.eventId);
  if (!l) throw new Problem(404, "not_found", "No such event.");
  if (l[5] !== "Needs action") throw new Problem(409, "nothing_to_hand_over", "Nothing is waiting to be handed over.");
  const owners = bodyOf<Handover>(ctx).owners ?? {};
  const missing = lifeEvent(l).owns.filter((o) => !owners[o.name]);
  if (missing.length) throw new Problem(422, "owner_required", `Choose a new owner for ${missing.map((o) => o.name).join(", ")}.`);
  l[5] = "Scheduled";
  l[4] = `Ownership handed over; access changes on ${l[3]}`;
  return lifeEvent(l);
};

// ---------- delegations ----------

/** [from, from unit, to, what, when, why, status] */
type DelegTuple = [string, string, string, string, string, string, string];
const delegation = (d: DelegTuple): Delegation => ({ id: slug(`${d[0]} ${d[2]} ${d[4]}`), from: d[0], fromUnit: d[1], to: d[2], what: d[3], when: d[4], why: d[5], status: d[6] });
const DELEG_SCOPES = ["Everything (additional charge)", "Approvals only", "Assistants and collections they own", "Chosen assistants"];

const listDelegations: Computed = (): DelegationsView => {
  const items = table<DelegTuple>("deleg").map(delegation);
  return {
    items,
    total: items.length,
    people: directory().map(choice),
    assistants: D.assistants.filter((a) => a.status !== "Not started").map((a) => a.name),
    scopes: DELEG_SCOPES,
  };
};

const createDelegation: Computed = (ctx) => {
  const b = bodyOf<DelegationCreate>(ctx);
  const f = D.people[b.fromId ?? ""];
  const t = D.people[b.toId ?? ""];
  if (!f || !t) throw new Problem(422, "pick_people", "Pick who is away and who acts for them.");
  if (f.id === t.id) throw new Problem(422, "same_person", "Pick a different person to act for them.");
  const what = b.what ?? DELEG_SCOPES[0] ?? "";
  if (!DELEG_SCOPES.includes(what)) throw new Problem(422, "unknown_scope", "Pick what they act for.");
  const s = b.starts ?? "";
  const e = b.ends ?? "";
  if (!s) throw new Problem(422, "start_required", "Pick a start date.");
  if (e && e < s) throw new Problem(422, "ends_before_start", "The end date is before the start.");
  const chosen = b.assistants ?? [];
  if (what === "Chosen assistants" && !chosen.length) throw new Problem(422, "assistants_required", "Pick at least one assistant.");
  const row: DelegTuple = [f.name, f.dept, t.name, what === "Chosen assistants" ? chosen.join(", ") : what, `${short(s)} – ${e ? short(e) : "open"}`, (b.reason ?? "").trim() || "Leave cover", s <= TODAY ? "Active" : "Scheduled"];
  table<DelegTuple>("deleg").unshift(row);
  return delegation(row);
};

const endDelegation: Computed = (ctx) => {
  const d = table<DelegTuple>("deleg").find((x) => delegation(x).id === ctx.params.delegationId);
  if (!d) throw new Problem(404, "not_found", "No such delegation.");
  if (d[6] === "Ended") throw new Problem(409, "already_ended", "This delegation has already ended.");
  d[6] = "Ended";
  return delegation(d);
};

// ---------- access reviews ----------

/** [name, status, window, progress %, reviewers, outcome] */
type ReviewTuple = [string, string, string, number, number, string];
/** [user id, grant, via, reviewer id, decision] */
type ItemTuple = [string, string, string, string, ReviewItem["decision"]];
interface ReviewMeta { what: string[]; depts: string[]; by: string; auto: boolean; repeat: boolean }
const meta = () => D.reviewMeta as Record<string, ReviewMeta>;
const COVERS = ["Assistant access by group", "Admin roles", "Local accounts", "Vendor accounts", "Confidential collections", "Delegations"];

function review(r: ReviewTuple): AccessReview {
  const m = meta()[r[0]];
  return {
    id: slug(r[0]), name: r[0], status: r[1], window: r[2], progress: r[3], reviewers: r[4], outcome: r[5],
    covers: m?.what ?? null, departments: m?.depts ?? null, reviewedBy: m?.by ?? null, removeUnconfirmed: m?.auto ?? null, repeats: m?.repeat ?? null,
  };
}
const item = (r: ItemTuple): ReviewItem => ({ id: slug(`${r[0]} ${r[1]}`), userId: r[0], name: personName(r[0]), grant: r[1], via: r[2], reviewer: personName(r[3]), decision: r[4] });

const waiting = () => [
  { team: "Commercial – Division heads", pending: 4, lead: personName("u1") },
  { team: "O&M – Circle 2", pending: 3, lead: personName("u10") },
  { team: "Finance – Corporate office", pending: 1, lead: personName("u8") },
];

const getReviews: Computed = (): ReviewsView => ({
  reviews: table<ReviewTuple>("reviews").map(review),
  items: table<ItemTuple>("reviewItems").map(item),
  waiting: waiting(),
  options: { covers: COVERS, reviewedBy: ["Each person’s manager", "Department admins", "Assistant and collection owners", "Sponsors (local and vendor accounts)"], reminders: ["Weekly", "Every 3 days", "Only at the end"], departments: [...db.DEPTS] },
});

const scheduleReview: Computed = (ctx) => {
  const b = bodyOf<ReviewCreate>(ctx);
  const n = (b.name ?? "").trim();
  const covers = (b.covers ?? []).filter((c) => COVERS.includes(c));
  const depts = b.departments ?? [];
  const s = b.starts ?? "";
  const e = b.ends ?? "";
  if (!n) throw new Problem(422, "name_required", "Name the review.");
  if (table<ReviewTuple>("reviews").some((r) => r[0] === n)) throw new Problem(409, "review_exists", "A review with this name already exists.");
  if (!covers.length) throw new Problem(422, "covers_required", "Pick at least one thing to review.");
  if (s && e && e < s) throw new Problem(422, "ends_before_start", "The end date is before the start.");
  const row: ReviewTuple = [n, "Scheduled", `${short(s)} – ${short(e)}`, 0, depts.length ? depts.length * 2 : 18, `Starts ${short(s)}`];
  table<ReviewTuple>("reviews").unshift(row);
  meta()[n] = { what: covers, depts: depts.length ? depts : ["All departments"], by: b.reviewedBy ?? "Each person’s manager", auto: b.removeUnconfirmed !== false, repeat: b.repeats !== false };
  return review(row);
};

const cancelReview: Computed = (ctx): ActionResult => {
  const L = table<ReviewTuple>("reviews");
  const i = L.findIndex((r) => slug(r[0]) === ctx.params.reviewId);
  const r = L[i];
  if (!r) throw new Problem(404, "not_found", "No such review.");
  if (r[1] !== "Scheduled") throw new Problem(409, "already_started", "Only a review that hasn’t started can be cancelled.");
  L.splice(i, 1);
  return ok(`${r[0]} cancelled`);
};

const decideReviewItem: Computed = (ctx) => {
  const L = table<ItemTuple>("reviewItems");
  const r = L.find((x) => item(x).id === ctx.params.itemId);
  if (!r) throw new Problem(404, "not_found", "No such grant in this review.");
  const d = bodyOf<ReviewDecision>(ctx).decision;
  if (d !== "Pending" && d !== "Kept" && d !== "Removed") throw new Problem(422, "invalid_decision", "Keep, remove or undo.");
  r[4] = d;
  const q4 = table<ReviewTuple>("reviews").find((x) => x[0].includes("Q4"));
  if (q4) {
    const done = L.filter((x) => x[4] !== "Pending").length;
    q4[3] = Math.min(100, 64 + Math.round((done * 36) / L.length));
    q4[5] = `${String(412 + done)} of 642 grants reviewed`;
  }
  return item(r);
};

const remindReviewers: Computed = (ctx): ActionResult => {
  const team = (ctx.body as { team?: unknown } | null)?.team;
  const w = waiting().filter((x) => team === undefined || x.team === team);
  return ok(`Reminder sent to ${String(w.reduce((n, x) => n + x.pending, 0))} reviewers`);
};

// ---------- requests ----------

/** [id, user id, kind, detail, when] */
type RequestTuple = [string, string, string, string, string];

const listRequests: Computed = (): ListResponse<AccessRequest> => {
  const items = table<RequestTuple>("requests").map((r) => ({ id: r[0], userId: r[1], name: personName(r[1]), department: D.people[r[1]]?.dept ?? "", kind: r[2], detail: r[3], when: r[4] }));
  return { items, total: items.length };
};

const decideRequest: Computed = (ctx): ActionResult => {
  const L = table<RequestTuple>("requests");
  const i = L.findIndex((r) => r[0] === ctx.params.requestId);
  const r = L[i];
  if (!r) throw new Problem(404, "not_found", "No such request.");
  const d = bodyOf<RequestDecision>(ctx).decision;
  if (d !== "approve" && d !== "decline") throw new Problem(422, "invalid_decision", "Approve or decline.");
  L.splice(i, 1);
  const who = personName(r[1]);
  if (d === "approve" && r[2] === "Assistant access") {
    const as = D.assistants.find((a) => r[3].includes(a.name));
    const g = D.groups.find((x) => r[3].includes(x[0]));
    if (as && g && !audOf(as.id).includes(g[0])) {
      audOf(as.id).push(g[0]);
      return ok(`Approved · ${g[0]} added to ${as.name}’s audience · ${who} notified`);
    }
  }
  return ok(`${d === "approve" ? "Approved" : "Declined"} · ${who} notified`);
};

// ---------- service accounts ----------

/** [name, used by, owner id, can do, credential, rotate by, last used, status?] */
type SvcTuple = [string, string, string, string, string, string, string, string?];
const svc = (r: SvcTuple): ServiceAccount => ({ id: r[0], name: r[0], usedBy: r[1], ownerId: r[2], owner: personName(r[2]), canDo: r[3], credential: r[4], rotateBy: r[5], lastUsed: r[6], enabled: r[7] !== "Disabled" });
const svcById = (id: string) => {
  const r = table<SvcTuple>("svc").find((x) => x[0] === id);
  if (!r) throw new Problem(404, "not_found", `No service account ${id}.`);
  return r;
};

const listServiceAccounts: Computed = (): ServiceAccountsView => {
  const items = table<SvcTuple>("svc").map(svc);
  return {
    items,
    total: items.length,
    owners: directory().map(choice),
    credentials: ["Certificate", "Key in vault", "Workload identity (no secret)"],
    tools: CONNS.flatMap((c) => c.tools.filter((t) => t.on).map((t) => ({ name: t.name, system: c.name, kind: t.kind === "read" ? "Read" : t.kind === "write" ? "Write" : "Risky" }))),
  };
};

const createServiceAccount: Computed = (ctx) => {
  const b = bodyOf<ServiceAccountCreate>(ctx);
  const n = (b.name ?? "").trim();
  if (!/^[a-z0-9-]{4,}$/.test(n)) throw new Problem(422, "invalid_name", "Use lowercase letters, numbers and hyphens for the name.");
  if (table<SvcTuple>("svc").some((r) => r[0] === n)) throw new Problem(409, "name_taken", "That name is taken.");
  const can = b.canDo ?? [];
  if (!can.length) throw new Problem(422, "permissions_required", "Pick at least one thing it can do.");
  if (!D.people[b.ownerId ?? ""]) throw new Problem(422, "owner_required", "Pick an owner.");
  const row: SvcTuple = [n, (b.usedBy ?? "").trim() || "Integration", b.ownerId ?? "", can.join(", "), b.credential ?? "Certificate", "Jun 2027", "Never", "Active"];
  table<SvcTuple>("svc").unshift(row);
  return svc(row);
};

const updateServiceAccount: Computed = (ctx) => {
  const r = svcById(ctx.params.accountId ?? "");
  const b = bodyOf<ServiceAccountUpdate>(ctx);
  if (b.ownerId !== undefined) {
    if (!D.people[b.ownerId]) throw new Problem(422, "owner_required", "Pick an owner.");
    r[2] = b.ownerId;
  }
  if (b.enabled !== undefined) r[7] = b.enabled ? "Active" : "Disabled";
  return svc(r);
};

const rotateServiceAccount: Computed = (ctx) => {
  const r = svcById(ctx.params.accountId ?? "");
  r[5] = "Jun 2027";
  return svc(r);
};

// ---------- sign-in conditions ----------

/** [who, where, rule, On|Off] */
type RuleTuple = [string, string, string, string];
const RULES = ["Office network or VPN only", "India only", "Second factor every session", "Security key", "Managed device only", "Web only · no downloads · watermark", "Sign out after 1 hour idle"];
const WHERE = ["All", "Workspace", "Admin console", "Mobile app", "Vendor portal"];
const condition = (r: RuleTuple, i: number): SignInCondition => ({ id: `c${String(i + 1)}`, who: r[0], where: r[1], rule: r[2], on: r[3] !== "Off" });
const conditionIndex = (id: string) => {
  const i = Number(id.replace(/^c/, "")) - 1;
  if (!Number.isInteger(i) || !table<RuleTuple>("signRules")[i]) throw new Problem(404, "not_found", "No such condition.");
  return i;
};

const listSignInConditions: Computed = (): SignInConditionsView => {
  const items = table<RuleTuple>("signRules").map(condition);
  return {
    items,
    total: items.length,
    who: ["Anyone", "Admins", "Local accounts", "Vendors", "Field staff", "Unmanaged devices", ...D.groups.map((g) => `Group: ${g[0]}`), ...db.DEPTS.map((d) => `Department: ${d}`)],
    where: WHERE,
    rules: RULES,
  };
};

function ruleRow(ctx: Parameters<Computed>[0]): RuleTuple {
  const b = bodyOf<SignInConditionSave>(ctx);
  const rules = b.rules ?? [];
  if (!(b.who ?? "").trim()) throw new Problem(422, "who_required", "Pick who it applies to.");
  if (!WHERE.includes(b.where ?? "")) throw new Problem(422, "where_required", "Pick where it applies.");
  if (!rules.length) throw new Problem(422, "rule_required", "Pick at least one rule.");
  return [b.who ?? "", b.where ?? "", rules.join(" · "), b.on === false ? "Off" : "On"];
}

const createSignInCondition: Computed = (ctx) => {
  const L = table<RuleTuple>("signRules");
  L.push(ruleRow(ctx));
  return condition(L[L.length - 1] as RuleTuple, L.length - 1);
};

const updateSignInCondition: Computed = (ctx) => {
  const i = conditionIndex(ctx.params.conditionId ?? "");
  const L = table<RuleTuple>("signRules");
  const b = bodyOf<SignInConditionSave>(ctx);
  const cur = L[i] as RuleTuple;
  // Only the on/off switch changed: keep the stored wording (it may not be one of the editor's rules).
  L[i] = b.rules === undefined ? [cur[0], cur[1], cur[2], b.on === false ? "Off" : "On"] : ruleRow(ctx);
  return condition(L[i], i);
};

const deleteSignInCondition: Computed = (ctx): ActionResult => {
  table<RuleTuple>("signRules").splice(conditionIndex(ctx.params.conditionId ?? ""), 1);
  return ok("Condition deleted · recorded in the audit log");
};

export const accessPeople: Record<string, Computed> = {
  "access.getLifecycle": getLifecycle,
  "access.updateLifecycleRules": updateLifecycleRules,
  "access.handOver": handOver,
  "access.listDelegations": listDelegations,
  "access.createDelegation": createDelegation,
  "access.endDelegation": endDelegation,
  "access.getReviews": getReviews,
  "access.scheduleReview": scheduleReview,
  "access.cancelReview": cancelReview,
  "access.decideReviewItem": decideReviewItem,
  "access.remindReviewers": remindReviewers,
  "access.listRequests": listRequests,
  "access.decideRequest": decideRequest,
  "access.listServiceAccounts": listServiceAccounts,
  "access.createServiceAccount": createServiceAccount,
  "access.updateServiceAccount": updateServiceAccount,
  "access.rotateServiceAccount": rotateServiceAccount,
  "access.listSignInConditions": listSignInConditions,
  "access.createSignInCondition": createSignInCondition,
  "access.updateSignInCondition": updateSignInCondition,
  "access.deleteSignInCondition": deleteSignInCondition,
};
