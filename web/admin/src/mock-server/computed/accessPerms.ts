// Users & access: admin roles, access templates, document permissions and the permission tester
// (prototype p16, p17), answered from the shared demo model.
import type {
  CollectionAccess,
  CollectionAccessUpdate,
  DocumentPermissionsView,
  PermissionTest,
  PermissionTestResult,
  RoleAssignment,
  RoleAssignmentCreate,
  RolesView,
  TemplateDefinition,
  TemplateDelete,
  TemplateRow,
  TemplateSave,
  TemplatesView,
  TesterOptions,
} from "../../api/types/access";
import type { ActionResult } from "../../api/types/common";
import { colAcc, colConf, colPeople, effAccess, gDept, groupsByDept, setTpl, tplGroups, tplOf } from "../model/access";
import { K } from "../model/consts";
import { asstToolList } from "../model/connectors";
import { canMirror } from "../model/knowSources";
import { D, audOf, db, type Person } from "../model/db";
import { Problem, bodyOf, slug, type Computed } from "./types";

const choice = (u: Person) => ({ id: u.id, name: u.name, department: u.dept, office: u.office });
const col = (g: [string, string, number, string]) => ({ id: slug(g[0]), name: g[0], department: gDept(g[0]), members: g[2] });

// ---------- admin roles ----------

/** [name, description, people, grants] */
type RoleTuple = [string, string, number, number[]];
const roles = (): RoleTuple[] => D.roles as RoleTuple[];
const assignmentId = (r: [string, string, string, string]) => slug(`${r[0]} ${r[1]} ${r[2]}`);

function assignment(r: [string, string, string, string]): RoleAssignment {
  return { id: assignmentId(r), userId: r[0], name: D.people[r[0]]?.name ?? r[0], role: r[1], scope: r[2], expires: r[3] };
}

const getRoles: Computed = (): RolesView => ({
  roles: roles().map((r) => ({ name: r[0], description: r[1], people: r[2], grants: r[3].map(Boolean) })),
  permissions: D.perms as string[],
  assignments: D.roleAssign.map(assignment),
  scopes: ["Whole organisation", ...db.DEPTS.map((d) => `Department: ${d}`), ...D.assistants.map((a) => `Assistant: ${a.name}`)],
  people: D.U.map(choice),
});

const assignRole: Computed = (ctx) => {
  const b = bodyOf<RoleAssignmentCreate>(ctx);
  const u = D.people[b.userId ?? ""];
  if (!u) throw new Problem(422, "unknown_user", "Pick a person.");
  if (!roles().some((r) => r[0] === b.role && r[0] !== "Member")) throw new Problem(422, "unknown_role", "Pick an admin role.");
  const scope = b.scope ?? "Whole organisation";
  if (D.roleAssign.some((x) => x[0] === u.id && x[1] === b.role && x[2] === scope)) throw new Problem(409, "already_assigned", "They already have this role.");
  const row: [string, string, string, string] = [u.id, b.role ?? "", scope, b.expires === false ? "No expiry" : "Mar 2027"];
  D.roleAssign.push(row);
  if (u.role === "Member") u.role = row[1];
  return assignment(row);
};

const removeRole: Computed = (ctx): ActionResult => {
  const i = D.roleAssign.findIndex((r) => assignmentId(r) === ctx.params.assignmentId);
  const r = D.roleAssign[i];
  if (!r) throw new Problem(404, "not_found", "No such role assignment.");
  D.roleAssign.splice(i, 1);
  const u = D.people[r[0]];
  if (u?.role === r[1]) u.role = D.roleAssign.find((x) => x[0] === r[0])?.[1] ?? "Member";
  return { ok: true, message: "Role removed · recorded in audit log" };
};

// ---------- access templates ----------

const defs = (): Record<string, TemplateDefinition> => D.tplDef as Record<string, TemplateDefinition>;
function defOf(name: string): TemplateDefinition {
  return (defs()[name] ??= { up: "Own office", across: K.TPL_ACROSS[1] ?? "", depts: [], conf: "Never", match: "Office", ch: [...K.TPL_CH], agents: K.TPL_AGENTS[1] ?? "", share: true, dl: true, local: false });
}

function templateRow(t: [string, string, string, number]): TemplateRow {
  return {
    id: slug(t[0]),
    name: t[0],
    description: t[1],
    scope: t[2],
    definition: defOf(t[0]),
    groups: tplGroups(t[0]).map(col),
    collections: D.collections.filter((c) => colAcc(c[0]).tpl === t[0]).map((c) => c[0]),
    localAccounts: D.U.filter((u) => u.src === "Local" && (u as Person & { tpl?: string }).tpl === t[0]).map(choice),
  };
}

const listTemplates: Computed = (): TemplatesView => {
  const items = D.templates.map(templateRow);
  return {
    items,
    total: items.length,
    options: { up: K.TPL_UP, across: K.TPL_ACROSS, conf: K.TPL_CONF, match: K.TPL_MATCH, channels: K.TPL_CH, agents: K.TPL_AGENTS },
    departments: [...db.DEPTS],
    groupsByDepartment: groupsByDept(D.groups).map(([department, gs]) => ({ department, groups: gs.map((g) => ({ name: g[0], template: tplOf(g[0]) })) })),
  };
};

/** Same wording as the prototype's tplSentence, for a description left blank. */
export function templateSentence(x: TemplateDefinition): string {
  const across = x.across === "Chosen departments" ? (x.depts.length ? x.depts.join(", ") : "no department yet") : x.across.toLowerCase();
  const up = x.up === "Whole organisation" ? "whole organisation" : x.up.replace("Own ", "own ");
  return `Sees records of their ${up}, from ${across}. Confidential files: ${x.conf.toLowerCase()}. Uses ${x.ch.join(", ") || "no app"}. Agents: ${x.agents.toLowerCase()}.${x.share ? "" : " Can’t share chats outside their group."}${x.dl ? "" : " Downloads off."}`;
}

function saveTemplateTo(name: string | null, b: Partial<TemplateSave>): { row: TemplateRow; moved: number; left: number } {
  const n = (b.name ?? "").trim();
  const y = b.definition;
  if (!n) throw new Problem(422, "name_required", "Give the template a name.");
  if (!y) throw new Problem(422, "definition_required", "The template needs its rules.");
  if (D.templates.some((r) => r[0].toLowerCase() === n.toLowerCase() && r[0] !== name)) throw new Problem(409, "template_exists", "A template with this name already exists.");
  if (!y.ch.length) throw new Problem(422, "apps_required", "Pick at least one app.");
  if (y.across === "Chosen departments" && !y.depts.length) throw new Problem(422, "departments_required", "Pick at least one department.");
  const scope = `${y.up}${y.across === "Chosen departments" ? ` · ${y.depts.join(", ")}` : y.across === "All departments" ? " · all departments" : ""} · by ${y.match.toLowerCase()}`;
  let row = name ? D.templates.find((r) => r[0] === name) : undefined;
  if (!row) {
    row = [n, "", "", 0];
    D.templates.push(row);
  }
  if (name && name !== n) {
    const tpl = D.grpTpl as Record<string, string>;
    for (const g of Object.keys(tpl)) if (tpl[g] === name) tpl[g] = n;
    for (const c of D.collections) if (colAcc(c[0]).tpl === name) colAcc(c[0]).tpl = n;
    Reflect.deleteProperty(defs(), name);
  }
  row[0] = n;
  row[1] = (b.description ?? "").trim() || templateSentence(y);
  row[2] = scope;
  defs()[n] = y;
  const ticked = b.groups ?? [];
  let moved = 0;
  for (const g of ticked) if (tplOf(g) !== n) { setTpl(g, n); moved++; }
  const fallback = D.templates.find((r) => r[0] !== n) ?? row;
  let left = 0;
  for (const g of D.groups) {
    if (tplOf(g[0]) === n && !ticked.includes(g[0])) {
      setTpl(g[0], fallback[0] === n ? n : g[3] === "Corporate office" && n !== "Corporate office" ? "Corporate office" : fallback[0]);
      left++;
    }
  }
  return { row: templateRow(row), moved, left };
}

const templateById = (id: string) => {
  const t = D.templates.find((x) => slug(x[0]) === id);
  if (!t) throw new Problem(404, "not_found", `No template ${id}.`);
  return t;
};

const createTemplate: Computed = (ctx) => saveTemplateTo(null, bodyOf<TemplateSave>(ctx)).row;
const saveTemplate: Computed = (ctx) => saveTemplateTo(templateById(ctx.params.templateId ?? "")[0], bodyOf<TemplateSave>(ctx)).row;

const deleteTemplate: Computed = (ctx): ActionResult => {
  const t = templateById(ctx.params.templateId ?? "");
  const n = t[0];
  const others = D.templates.filter((x) => x[0] !== n);
  if (!others.length) throw new Problem(409, "last_template", "Keep at least one template.");
  const to = bodyOf<TemplateDelete>(ctx).moveTo ?? others[0]?.[0] ?? "";
  const gs = tplGroups(n);
  const cols = D.collections.filter((c) => colAcc(c[0]).tpl === n);
  for (const g of gs) setTpl(g[0], to);
  for (const c of cols) colAcc(c[0]).tpl = to;
  D.templates.splice(D.templates.indexOf(t), 1);
  Reflect.deleteProperty(defs(), n);
  return { ok: true, message: `${n} deleted${gs.length || cols.length ? ` · moved to ${to}` : ""} · recorded in audit log` };
};

// ---------- document permissions ----------

function collectionAccess(c: (typeof D.collections)[number]): CollectionAccess {
  const a = colAcc(c[0]);
  return {
    id: slug(c[0]),
    name: c[0],
    owner: c[1],
    documents: c[3],
    allStaff: a.all,
    groups: [...a.groups],
    named: [...a.named],
    departments: [...new Set(a.groups.map(gDept))],
    people: colPeople(c[0]),
    template: a.tpl,
    confidential: colConf(c[0]),
    rulesFrom: c[8],
    lastSync: c[6],
    mirror: canMirror(c) && (a.mirror ?? true),
    canMirror: canMirror(c),
    ownChats: !colConf(c[0]) && a.own !== false,
  };
}

const getDocumentPermissions: Computed = (): DocumentPermissionsView => ({
  collections: D.collections.map(collectionAccess),
  groups: D.groups.map((g) => ({
    ...col(g),
    canSearch: D.collections.filter((c) => { const a = colAcc(c[0]); return a.all || a.groups.includes(g[0]); }).map((c) => c[0]),
    template: tplOf(g[0]),
  })),
  templates: D.templates.map((t) => t[0]),
  people: D.U.map(choice),
  stats: { documentsWithRules: 141820, lastSync: "14 min ago", leaks: 0, confidential: D.collections.filter((c) => colConf(c[0])).length },
});

const updateCollectionAccess: Computed = (ctx) => {
  const c = D.collections.find((x) => slug(x[0]) === ctx.params.collectionId);
  if (!c) throw new Problem(404, "not_found", "No such collection.");
  const b = bodyOf<CollectionAccessUpdate>(ctx);
  const tpl = b.template ?? colAcc(c[0]).tpl;
  const conf = tpl === "Confidential files";
  const groups = (b.groups ?? []).filter((g) => D.groups.some((x) => x[0] === g));
  const named = conf ? (b.named ?? []).filter((id) => D.people[id]) : [];
  const all = !conf && b.allStaff === true;
  if (!all && !groups.length && !named.length) throw new Problem(422, "nobody", "Choose at least one group, or All staff.");
  const prev = colAcc(c[0]);
  const mirror = canMirror(c) && (b.mirror ?? prev.mirror ?? true);
  const own = !conf && (b.ownChats ?? prev.own ?? true);
  Object.assign(prev, { tpl, all, groups, named, mirror, own });
  return collectionAccess(c);
};

// ---------- permission tester ----------


const getTesterOptions: Computed = (): TesterOptions => ({
  people: D.U.map(choice),
  assistants: D.assistants.filter((a) => a.status !== "Not started").map((a) => ({ id: a.id, name: a.name, department: a.dept, status: a.status })),
});

const runPermissionTest: Computed = (ctx): PermissionTestResult => {
  const b = bodyOf<PermissionTest>(ctx);
  const u = D.people[b.userId ?? ""];
  const as = D.assistants.find((x) => x.id === b.assistantId);
  if (!u || !as) throw new Problem(422, "pick_both", "Pick a person and an assistant.");
  const e = effAccess(u);
  const use = e.assistants.find((x) => x.a.id === as.id);
  const q = (b.question ?? "").trim();
  const askConf = /board|vigilance|salary/i.test(q);
  const boardOk = e.collections.find((c) => c.name === "Board papers")?.on ?? false;
  const tools = asstToolList(as.id).map((t) => ({ name: t.name, kind: t.kind === "read" ? "Read" : t.kind === "write" ? "Write" : "Risky" }));
  const searchable = e.collections.filter((c) => c.on).length;
  return {
    userId: u.id,
    userName: u.name,
    assistantId: as.id,
    assistantName: as.name,
    blocked: !use || (askConf && !boardOk),
    canUseVia: use?.via ?? [],
    groups: e.groups,
    audience: use ? [] : audOf(as.id),
    collections: e.collections.map((c) => ({ name: c.name, on: c.on, via: c.via, confidential: c.conf })),
    tools: tools.map((t) => ({ name: t.name, kind: t.kind })),
    features: { on: e.features.filter((f) => f.on).length, total: e.features.length },
    models: e.models.filter((m) => m.on).map((m) => m.name),
    question: q ? { text: q, outcome: !use ? "cannot_open" : askConf && !boardOk ? "confidential_only" : "answered", searchable } : null,
  };
};

export const accessPerms: Record<string, Computed> = {
  "access.getRoles": getRoles,
  "access.assignRole": assignRole,
  "access.removeRole": removeRole,
  "access.listTemplates": listTemplates,
  "access.createTemplate": createTemplate,
  "access.saveTemplate": saveTemplate,
  "access.deleteTemplate": deleteTemplate,
  "access.getDocumentPermissions": getDocumentPermissions,
  "access.updateCollectionAccess": updateCollectionAccess,
  "access.getTesterOptions": getTesterOptions,
  "access.runPermissionTest": runPermissionTest,
};
