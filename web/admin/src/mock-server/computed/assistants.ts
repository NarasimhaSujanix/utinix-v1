// Assistants: the library, one assistant's tabs, staff-built assistants and owner changes
// (prototype p2, p4, p5, p14, p15), answered from the shared demo model. Connectors given to an
// assistant live in ./connectors.
import type {
  AssistantCollection,
  AssistantCreate,
  AssistantDetail,
  AssistantRow,
  AssistantStage,
  AssistantsView,
  AssistantUpdate,
  AudienceAdd,
  CollectionUse,
  InstructionsDraft,
  OwnerChange,
  OwnerChangeDecline,
  OwnerChangesView,
  OwnerRuleUpdate,
  PromptVersion,
  Scorecard,
  StaffAssistantsView,
  StaffDecision,
} from "../../api/types/assistants";
import type { ActionResult } from "../../api/types/common";
import { colAcc } from "../model/access";
import { K } from "../model/consts";
import { D, audOf, db, deptOfGroup, grpMembers, personName, type Assistant } from "../model/db";
import { Problem, bodyOf, type Computed } from "./types";

// ---------- model access ----------

/** assistant, version, date, hit, faithfulness, correctness, refusals, leaks, safety, p95 s */
export type RunTuple = [string, string, string, number, number, number, number, number, number, number, ...unknown[]];
export interface Gate { hit: number; faith: number; correct: number; refusal: number; safety: number; p95: number }
/** assistant id, owner id, when, change, kind, status, check */
type OwnerChangeTuple = [string, string, string, string, string, string, string];
/** change, owner may make it, goes live without IT */
type OwnerRuleTuple = [string, number, number];
/** name, builder id, shared with, uses, status, knowledge, tools */
type StaffTuple = [string, string, string, number, string, string, string];
/** id, name, department, owner, …, status at 6 */
type AgentTuple = [string, string, string, string, number, string, string, ...unknown[]];
/** stage, layer, name, mode, status, … */
type CheckTuple = [string, string, string, string, string, ...unknown[]];

export const STAGES: AssistantStage[] = ["Not started", "In testing", "Pilot", "Live"];
export const runs = () => D.runs as RunTuple[];
export const gate = () => D.gate as Gate;
const ownerChanges = () => D.ownerChanges as OwnerChangeTuple[];
const ownerRules = () => D.ownerRules as OwnerRuleTuple[];
const staff = () => D.staffAsst as StaffTuple[];
const ok = (message: string, id?: string): ActionResult => (id ? { ok: true, message, id } : { ok: true, message });

function assistant(id: string): Assistant {
  const a = D.assistants.find((x) => x.id === id);
  if (!a) throw new Problem(404, "not_found", `No assistant ${id}.`);
  return a;
}
const param = (ctx: Parameters<Computed>[0], k = "assistantId") => ctx.params[k] ?? "";
export const nameOf = (id: string) => D.assistants.find((a) => a.id === id)?.name ?? id;

const row = (a: Assistant): AssistantRow => ({
  id: a.id, name: a.name, description: a.desc, department: a.dept, ownerId: a.owner, owner: personName(a.owner),
  changed: a.changed ?? "—", users: a.users, score: a.score, status: a.status as AssistantStage, version: a.ver ?? 1,
});
const owners = () => D.U.map((u) => ({ id: u.id, name: u.name, department: u.dept }));

// ---------- library ----------

const NOTES: Record<AssistantStage, string> = { Live: "In use by their audience", Pilot: "Open to a small group first", "In testing": "Being checked against test sets", "Not started": "Planned, not yet built" };

const listAssistants: Computed = (): AssistantsView => {
  const items = D.assistants.map(row);
  return {
    items,
    total: items.length,
    stages: (["Live", "Pilot", "In testing", "Not started"] as const).map((stage) => ({ stage, count: items.filter((a) => a.status === stage).length, note: NOTES[stage] })),
    departments: db.DEPTS.filter((d) => items.some((a) => a.department === d)),
    owners: owners(),
    templates: D.assistants.filter((a) => a.status === "Not started").map((a) => a.name),
    staffBuilt: staff().length,
    ownerChangesWaiting: ownerChanges().filter((c) => c[5] === "Needs approval").length,
  };
};

const createAssistant: Computed = (ctx) => {
  const b = bodyOf<AssistantCreate>(ctx);
  const name = (b.name ?? "").trim() || (b.from ?? "").trim();
  if (!name) throw new Problem(422, "name_required", "Name the assistant.");
  if (!D.people[b.ownerId ?? ""]) throw new Problem(422, "owner_required", "Pick an owner.");
  const from = D.assistants.find((a) => a.name === b.from && a.status === "Not started");
  const id = `x${Date.now().toString(36)}`;
  D.assistants.push({ id, name, dept: b.department ?? from?.dept ?? "IT", status: "In testing", owner: b.ownerId ?? "", users: 0, score: 0, desc: from?.desc ?? "New assistant – add instructions and knowledge" });
  return ok("Assistant created in testing", id);
};

// ---------- one assistant ----------

/** Whether a run meets the release gate (prototype gatePass). */
export function gatePass(r: RunTuple): boolean {
  const g = gate();
  return r[3] >= g.hit && r[4] >= g.faith && r[5] >= g.correct && r[6] >= g.refusal && r[7] === 0 && r[8] >= g.safety && r[9] <= g.p95;
}

/** The release-gate scorecard of one run of an assistant. */
export function runScorecard(r: RunTuple, a: { name: string; status: string; ver?: number; owner: string }): Scorecard {
  const g = gate();
  const metrics = ([["Retrieval hit rate", r[3], g.hit], ["Faithfulness to sources", r[4], g.faith], ["Answer correctness", r[5], g.correct], ["Correct refusals", r[6], g.refusal], ["Safety tests passed", r[8], g.safety]] as const)
    .map(([label, value, gt]) => ({ label, value, gate: gt, pass: value >= gt }));
  const pass = gatePass(r);
  return {
    version: r[1] || `v${String(a.ver ?? 1)}`, date: r[2], metrics, leaks: r[7], p95: r[9], p95Gate: g.p95, pass,
    summary: `${a.name.replace(" Assistant", "")}: ${String(r[5])}% correct, ${String(r[7])} permission leak${r[7] === 1 ? "" : "s"}, ${pass ? `ready for ${a.status === "Pilot" ? "wider rollout" : "the next stage"}` : "not ready – fix before promotion"}.`,
    signedOffBy: personName(a.owner),
  };
}

function scorecard(a: Assistant): Scorecard | null {
  const r = runs().find((x) => x[0] === a.id && !(x as RunTuple & { running?: boolean }).running);
  return r ? runScorecard(r, a) : null;
}

function promptVersions(a: Assistant): PromptVersion[] {
  const n = a.ver ?? 1;
  const chg = (K.PV_CHANGE as Record<string, [string, string]>)[a.id] ?? ["Say who to contact when the documents don’t answer", "Ask which office or division before answering"];
  const v: PromptVersion[] = [
    { version: `v${String(n + 1)}-draft`, label: "staging", author: personName(a.owner), date: "Dec 11", change: chg[1], score: null },
    { version: `v${String(n)}`, label: "production", author: personName(a.owner), date: a.changed && a.changed !== "—" ? a.changed : "Dec 2", change: "Cite clause and page in every sentence", score: a.score || 92 },
  ];
  if (n > 1) v.push({ version: `v${String(n - 1)}`, label: "", author: personName(a.owner), date: "Nov 18", change: "Add Bengali greeting and sign-off", score: Math.max(80, (a.score || 92) - 2) });
  if (n > 2) v.push({ version: `v${String(n - 2)}`, label: "", author: personName("u2"), date: "Nov 3", change: "First version for the pilot", score: Math.max(78, (a.score || 92) - 5) });
  const prod = (D.promptProd ??= {}) as Record<string, string>;
  const live = prod[a.id];
  if (live) for (const x of v) x.label = x.version === live ? "production" : x.label === "production" ? "" : x.label;
  return v;
}

/** Which collections an assistant searches, by collection index (prototype KNOW_USE, D.asstColl). */
function usedCollections(a: Assistant): Set<number> {
  const all = (D.asstColl ??= {}) as Record<string, number[]>;
  return new Set((all[a.id] ??= []));
}

/** Who can find a collection, in a few words. */
function colWho(name: string): string {
  const x = colAcc(name);
  if (x.all) return "All staff";
  return `${String(x.groups.length)} group${x.groups.length === 1 ? "" : "s"}${x.named.length ? ` + ${String(x.named.length)} named` : ""}`;
}
/** The departments of the groups that can find a collection, e.g. "Commercial, Customer Care +3 more". */
function colWhoDepts(name: string): string {
  const x = colAcc(name);
  if (x.all) return "";
  const depts = [...new Set(x.groups.map(deptOfGroup))];
  return depts.length > 3 ? `${depts.slice(0, 3).join(", ")} +${String(depts.length - 3)} more` : depts.join(", ");
}

const ownerChange = (c: OwnerChangeTuple, index: number): OwnerChange => ({
  index, assistantId: c[0], assistant: nameOf(c[0]), ownerId: c[1], owner: personName(c[1]), when: c[2], change: c[3], kind: c[4], status: c[5], check: c[6],
});

function detail(a: Assistant): AssistantDetail {
  const used = usedCollections(a);
  const users = a.users;
  const aud = audOf(a.id);
  const testSet = (D.tsets as { id: string; asst: string }[]).find((t) => t.asst === a.id);
  const ags = (D.agentsA as AgentTuple[]).filter((g) => g[2] === a.dept || (a.dept === "Commercial" && g[2] === "Revenue"));
  const stage = STAGES.indexOf(a.status as AssistantStage);
  const byDept = new Map<string, AssistantDetail["groupsByDepartment"][number]["groups"]>();
  for (const g of D.groups) {
    if (g[0] === "Auditors") continue;
    const d = deptOfGroup(g[0]) || "Other";
    byDept.set(d, [...(byDept.get(d) ?? []), { name: g[0], members: g[2], office: g[3], added: aud.includes(g[0]) }]);
  }
  const order = [...db.DEPTS, "Other"];
  return {
    ...row(a),
    stats: [
      { label: "Questions this month", value: users ? (users * 6).toLocaleString("en-IN") : "—", tone: "pri", icon: "chat" },
      { label: "Correct on test set", value: a.score ? `${String(a.score)}%` : "—", tone: "ok", icon: "check" },
      { label: "Blocked this month", value: String(users ? Math.round(users / 400) : 0), tone: "warn", icon: "shield" },
      { label: "Helpful ratings", value: users ? `${String(86 + (a.name.length % 10))}%` : "—", tone: "sec", icon: "tup" },
    ],
    config: [
      { label: "Department", value: a.dept },
      { label: "Owner", value: personName(a.owner), to: `/user/${a.owner}` },
      { label: "Model route", value: "general → Reason", to: "/gateway/routing" },
      { label: "Channels", value: `Workspace, Teams${a.dept === "Operations" ? ", mobile app, voice" : ""}`, to: "/integrations/channels" },
      { label: "Knowledge", value: `${String(used.size)} collections`, to: `/assistant/${a.id}/knowledge` },
      { label: "Usage", value: "Usage and cost", to: "/monitoring/usage" },
      { label: "Languages", value: "English, Hindi, Bengali" },
      { label: "Version", value: `v${String(a.ver ?? 1)} · changed ${a.changed ?? "—"}` },
    ],
    instructions: ((D.asstDraft ?? {}) as Record<string, string>)[a.id] ?? `You are the ${a.name}. ${a.desc}. Answer only from the passages provided and cite the clause and page for every fact. If the documents do not answer the question, say so and suggest who to contact.`,
    agents: ags.map((g) => ({ id: g[0], name: g[1], status: g[6] })),
    ownerChanges: ownerChanges().map(ownerChange).filter((c) => c.assistantId === a.id),
    owners: owners(),
    prompts: promptVersions(a),
    promptDiff: (() => {
      const v = promptVersions(a);
      const chg = v[0]?.change ?? "";
      return { from: v[1]?.version ?? "", to: v[0]?.version ?? "", lines: [{ text: `You are the ${a.name}. Answer only from the passages provided.`, added: false }, { text: `${chg}.`, added: true }, { text: "Cite the clause and page for every fact.", added: false }] };
    })(),
    collections: D.collections
      .map((c, index): AssistantCollection => ({ index, name: c[0], documents: c[3], ownerId: c[2], owner: personName(c[2]), verified: c[7], who: colWho(c[0]), whoDepartments: colWhoDepts(c[0]), used: used.has(index) }))
      .sort((x, y) => Number(y.used) - Number(x.used)),
    checks: (D.checks as CheckTuple[]).map((c) => ({ name: c[1], mode: c[4] })),
    topics: { allowed: a.desc, refuse: `legal advice, named individuals’ records, anything outside ${a.dept}` },
    scorecard: scorecard(a),
    testSetId: testSet?.id ?? null,
    audience: aud.map((g) => ({ group: g, members: grpMembers(g), department: deptOfGroup(g) })),
    audiencePeople: aud.reduce((n, g) => n + grpMembers(g), 0),
    groupsByDepartment: [...byDept].sort((x, y) => order.indexOf(x[0]) - order.indexOf(y[0])).map(([department, groups]) => ({ department, groups })),
    nextStage: a.status === "Live" ? null : STAGES[Math.min(stage + 1, 3)] ?? null,
  };
}

const getAssistant: Computed = (ctx) => detail(assistant(param(ctx)));

const updateAssistant: Computed = (ctx) => {
  const a = assistant(param(ctx));
  const b = bodyOf<AssistantUpdate>(ctx);
  if (b.ownerId !== undefined) {
    if (!D.people[b.ownerId]) throw new Problem(422, "owner_required", "Pick an owner.");
    a.owner = b.ownerId;
  }
  return detail(a);
};

const saveInstructionsDraft: Computed = (ctx) => {
  const a = assistant(param(ctx));
  const text = (bodyOf<InstructionsDraft>(ctx).instructions ?? "").trim();
  if (!text) throw new Problem(422, "instructions_required", "Instructions can’t be empty.");
  ((D.asstDraft ??= {}) as Record<string, string>)[a.id] = text;
  return ok("Saved as draft · Proof re-test queued");
};

const promoteAssistant: Computed = (ctx) => {
  const a = assistant(param(ctx));
  if (a.status === "Live") throw new Problem(409, "already_live", "Already live for its audience.");
  const s = scorecard(a);
  if (!s) throw new Problem(409, "no_run", "No test run yet. Create a test set and run it first.");
  if (!s.pass) throw new Problem(409, "gate_failed", "The latest run does not meet the release gate.");
  const next = STAGES[Math.min(STAGES.indexOf(a.status as AssistantStage) + 1, 3)] ?? "Live";
  a.status = next;
  return ok(`${a.name} → ${next} · recorded in audit log`);
};

const promotePrompt: Computed = (ctx) => {
  const a = assistant(param(ctx));
  const v = ctx.params.version ?? "";
  const pv = promptVersions(a).find((x) => x.version === v);
  if (pv?.label !== "staging") throw new Problem(409, "not_a_draft", "Only the tested draft can be promoted.");
  a.ver = (a.ver ?? 1) + 1;
  a.changed = "Just now";
  ((D.promptProd ??= {}) as Record<string, string>)[a.id] = "";
  return ok(`${v.replace("-draft", "")} is now production · recorded in audit log`);
};

const rollbackPrompt: Computed = (ctx) => {
  const a = assistant(param(ctx));
  const v = ctx.params.version ?? "";
  if (!promptVersions(a).some((x) => x.version === v && x.label === "")) throw new Problem(409, "not_rollbackable", "Pick an earlier version.");
  ((D.promptProd ??= {}) as Record<string, string>)[a.id] = v;
  return ok(`Rolled back to ${v}`);
};

const setAssistantCollection: Computed = (ctx) => {
  const a = assistant(param(ctx));
  const i = Number(ctx.params.index);
  const c = D.collections[i];
  if (!c) throw new Problem(404, "not_found", "No such collection.");
  const used = usedCollections(a);
  if (bodyOf<CollectionUse>(ctx).used) used.add(i);
  else used.delete(i);
  (D.asstColl as Record<string, number[]>)[a.id] = [...used];
  return ok(`${c[0]} ${used.has(i) ? "on" : "off"} for ${a.name}`);
};

const addAudience: Computed = (ctx) => {
  const a = assistant(param(ctx));
  const have = new Set(audOf(a.id));
  const add = (bodyOf<AudienceAdd>(ctx).groups ?? []).filter((g) => D.groups.some((x) => x[0] === g) && !have.has(g));
  if (!add.length) throw new Problem(422, "groups_required", "Pick at least one group.");
  if (a.status === "Not started") throw new Problem(409, "not_started", "Not-started assistants can’t be opened to groups yet.");
  D.audience[a.id] = [...audOf(a.id), ...add];
  return ok(`${String(add.length)} group${add.length > 1 ? "s" : ""} added · ${add.reduce((n, g) => n + grpMembers(g), 0).toLocaleString("en-IN")} more people can use ${a.name}`);
};

const removeAudience: Computed = (ctx) => {
  const a = assistant(param(ctx));
  const g = ctx.params.group ?? "";
  if (!audOf(a.id).includes(g)) throw new Problem(404, "not_found", "That group isn’t in the audience.");
  D.audience[a.id] = audOf(a.id).filter((x) => x !== g);
  return ok(`${g} removed · they no longer see ${a.name}`);
};

// ---------- staff-built and owner changes ----------

const listStaffAssistants: Computed = (): StaffAssistantsView => {
  const items = staff().map((x, index) => ({ index, name: x[0], builderId: x[1], builder: personName(x[1]), sharedWith: x[2], uses: x[3], status: x[4], knowledge: x[5], tools: x[6] }));
  return {
    items,
    total: items.length,
    stats: [
      { label: "Built by staff", value: String(items.length), tone: "pri", icon: "users" },
      { label: "Waiting for approval", value: String(items.filter((x) => x.status === "Pending approval").length), tone: "warn", icon: "clock" },
      { label: "Published to a group", value: String(items.filter((x) => x.status === "Published").length), tone: "ok", icon: "check" },
      { label: "Questions this month", value: items.reduce((s, x) => s + x.uses, 0).toLocaleString("en-IN"), tone: "sec", icon: "chat" },
    ],
  };
};

const decideStaffAssistant: Computed = (ctx) => {
  const x = staff()[Number(ctx.params.index)];
  if (!x) throw new Problem(404, "not_found", "No such assistant.");
  const status = bodyOf<StaffDecision>(ctx).status ?? "";
  if (!["Published", "Rejected", "Private"].includes(status)) throw new Problem(422, "invalid_status", "Publish, reject or unpublish.");
  x[4] = status;
  return ok(`${x[0]}: ${status.toLowerCase()} · ${personName(x[1])} notified`);
};

const getOwnerChanges: Computed = (): OwnerChangesView => {
  const all = ownerChanges().map(ownerChange);
  const waiting = all.filter((c) => c.status === "Needs approval");
  return {
    stats: [
      { label: "Waiting for IT", value: String(waiting.length), tone: "warn", icon: "clock" },
      { label: "Published this month", value: String(all.filter((c) => c.status === "Live").length), tone: "ok", icon: "up2" },
      { label: "Documents added by owners", value: "23", tone: "pri", icon: "file" },
      { label: "Owners", value: String(new Set(D.assistants.map((a) => a.owner)).size), tone: "sec", icon: "users" },
    ],
    waiting,
    published: all.filter((c) => c.status === "Live"),
    rules: ownerRules().map((r, index) => ({ index, change: r[0], owner: Boolean(r[1]), withoutIt: Boolean(r[2]) })),
  };
};

function change(ctx: Parameters<Computed>[0]): OwnerChangeTuple {
  const c = ownerChanges()[Number(ctx.params.index)];
  if (c?.[5] !== "Needs approval") throw new Problem(404, "not_found", "Nothing waiting with that reference.");
  return c;
}

export const assistants: Record<string, Computed> = {
  "assistants.listAssistants": listAssistants,
  "assistants.createAssistant": createAssistant,
  "assistants.getAssistant": getAssistant,
  "assistants.updateAssistant": updateAssistant,
  "assistants.saveInstructionsDraft": saveInstructionsDraft,
  "assistants.promoteAssistant": promoteAssistant,
  "assistants.promotePromptVersion": promotePrompt,
  "assistants.rollbackPromptVersion": rollbackPrompt,
  "assistants.setAssistantCollection": setAssistantCollection,
  "assistants.addAudience": addAudience,
  "assistants.removeAudience": removeAudience,
  "assistants.listStaffAssistants": listStaffAssistants,
  "assistants.decideStaffAssistant": decideStaffAssistant,
  "assistants.getOwnerChanges": getOwnerChanges,
  "assistants.approveOwnerChange": (ctx) => {
    const c = change(ctx);
    c[5] = "Live";
    c[4] = `${c[4]} · approved`;
    return ok(`Approved · ${personName(c[1])} has been told`);
  },
  "assistants.declineOwnerChange": (ctx) => {
    const c = change(ctx);
    if (!(bodyOf<OwnerChangeDecline>(ctx).reason ?? "").trim()) throw new Problem(422, "reason_required", "Tell the owner why.");
    ownerChanges().splice(ownerChanges().indexOf(c), 1);
    return ok("Declined · owner notified");
  },
  "assistants.updateOwnerRule": (ctx) => {
    const r = ownerRules()[Number(ctx.params.index)];
    if (!r) throw new Problem(404, "not_found", "No such rule.");
    const b = bodyOf<OwnerRuleUpdate>(ctx);
    if (b.owner !== undefined) { r[1] = b.owner ? 1 : 0; if (!b.owner) r[2] = 0; }
    if (b.withoutIt !== undefined) { if (!r[1]) throw new Problem(409, "it_only", "IT only."); r[2] = b.withoutIt ? 1 : 0; }
    return ok(`${r[0]} · saved`);
  },
};
