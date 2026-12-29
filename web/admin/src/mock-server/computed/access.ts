// Users & access, answered from the shared demo model.
import type {
  DepartmentCreate,
  DepartmentRow,
  DepartmentsView,
  DepartmentUpdate,
  EffectiveAccess,
  FeaturePermissionsUpdate,
  FeaturePermissionsView,
  GroupCreate,
  GroupDetail,
  GroupMembers,
  GroupsRow,
  GroupsView,
  GroupUpdate,
  PermissionRow,
  PersonChoice,
} from "../../api/types/access";
import {
  D,
  audOf,
  db,
  deptAssistants,
  deptMembers,
  deptOfGroup,
  moveGroup,
  type Department,
  type GroupTuple,
  type Person,
} from "../model/db";
import { colAcc, colConf, defaultPerm, dropGroupPerms, effAccess, features, fpOf, gDept, groupsByDept, modelAccess, setTpl, tplOf, ugroups } from "../model/access";
import type { ActionResult } from "../../api/types/common";
import { Problem, bodyOf, slug, type Computed } from "./types";

// ---------- groups ----------

const LOCAL = "Utinix (local)";
const STAGE = ["Live", "Pilot", "In testing", "Not started"];
const grpEnds = (): Record<string, string> => ((D.grpEnds ??= {}) as Record<string, string>);

const choice = (u: Person): PersonChoice => ({ id: u.id, name: u.name, department: u.dept, office: u.office });

function groupRow(g: GroupTuple): GroupsRow {
  const name = g[0];
  return {
    id: slug(name),
    group: name,
    department: deptOfGroup(name) || null,
    source: g[1],
    members: g[2],
    scope: g[3],
    assistants: D.assistants.filter((a) => audOf(a.id).includes(name)).map((a) => a.name),
    ...(name === "Auditors" ? { note: "Read-only: audit" } : {}),
    template: tplOf(name),
  };
}

function groupById(id: string): GroupTuple {
  const g = D.groups.find((x) => slug(x[0]) === id);
  if (!g) throw new Problem(404, "not_found", `No group ${id}.`);
  return g;
}

const listGroups: Computed = (): GroupsView => {
  const items = D.groups.map(groupRow);
  return {
    items,
    total: items.length,
    assistants: D.assistants.map((a) => ({ id: a.id, name: a.name, department: a.dept, status: a.status })),
    templates: D.templates.map((t) => t[0]),
    departments: [...db.DEPTS],
    people: D.U.map(choice),
  };
};

const getGroup: Computed = (ctx): GroupDetail => {
  const g = groupById(ctx.params.groupId ?? "");
  const name = g[0];
  const fp = fpOf(name);
  const def = defaultPerm();
  const fl = features();
  return {
    ...groupRow(g),
    local: g[1] === LOCAL,
    ends: grpEnds()[name] ?? null,
    departmentLabel: gDept(name),
    people: D.U.filter((u) => ugroups(u).includes(name)).map(choice),
    assistantChoices: [...D.assistants]
      .sort((x, y) => STAGE.indexOf(x.status) - STAGE.indexOf(y.status) || x.name.localeCompare(y.name))
      .map((a) => ({ id: a.id, name: a.name, department: a.dept, status: a.status, on: audOf(a.id).includes(name) })),
    collections: D.collections.map((c) => {
      const ac = colAcc(c[0]);
      return { name: c[0], on: ac.all || ac.groups.includes(name), allStaff: ac.all, confidential: colConf(c[0]) };
    }),
    features: {
      on: fl.filter((_, i) => (def.f[i] ?? false) || (fp.f[i] ?? false)).length,
      total: fl.length,
      added: fl.filter((_, i) => !(def.f[i] ?? false) && (fp.f[i] ?? false)).map((f) => f[0]),
    },
    templates: D.templates.map((t) => t[0]),
    everyone: D.U.map((u) => ({ ...choice(u), member: ugroups(u).includes(name) })),
  };
};

const updateGroup: Computed = (ctx) => {
  const g = groupById(ctx.params.groupId ?? "");
  const name = g[0];
  const body = bodyOf<GroupUpdate>(ctx);
  if (body.assistants) {
    const want = new Set(body.assistants);
    for (const a of D.assistants) {
      if (a.status === "Not started") continue;
      const list = audOf(a.id);
      const has = list.includes(name);
      if (want.has(a.id) && !has) list.push(name);
      else if (!want.has(a.id) && has) D.audience[a.id] = list.filter((x) => x !== name);
    }
  }
  if (body.collections) {
    const want = new Set(body.collections);
    for (const c of D.collections) {
      const ac = colAcc(c[0]);
      if (ac.all) continue;
      const has = ac.groups.includes(name);
      if (want.has(c[0]) && !has) ac.groups.push(name);
      else if (!want.has(c[0]) && has) ac.groups = ac.groups.filter((x) => x !== name);
    }
  }
  if (body.template) {
    if (!D.templates.some((t) => t[0] === body.template)) throw new Problem(422, "unknown_template", "No such access template.");
    setTpl(name, body.template);
  }
  return groupRow(g);
};

const createGroup: Computed = (ctx) => {
  const body = bodyOf<GroupCreate>(ctx);
  const name = (body.name ?? "").trim().replace(/\s+/g, "-");
  if (!name) throw new Problem(422, "name_required", "Give the group a name.");
  if (D.groups.some((g) => g[0].toLowerCase() === name.toLowerCase())) throw new Problem(409, "group_exists", "A group with this name already exists.");
  const members = (body.members ?? []).filter((id) => D.people[id]);
  const g: GroupTuple = [name, LOCAL, members.length, "Corporate office"];
  D.groups.push(g);
  setTpl(name, body.template ?? "Corporate office");
  fpOf(name);
  if (body.department) D.departments.find((w) => w.name === body.department)?.groups.push(name);
  for (const id of members) {
    const u = D.people[id];
    if (u) u.groups = [...ugroups(u), name].join(", ");
  }
  for (const id of body.assistants ?? []) audOf(id).push(name);
  if (body.ends) grpEnds()[name] = body.ends;
  return groupRow(g);
};

function localGroup(ctx: Parameters<Computed>[0]): GroupTuple {
  const g = groupById(ctx.params.groupId ?? "");
  if (g[1] !== LOCAL) throw new Problem(409, "directory_group", "Members of a directory group are managed in the directory.");
  return g;
}

const setGroupMembers: Computed = (ctx) => {
  const g = localGroup(ctx);
  const want = new Set(bodyOf<GroupMembers>(ctx).members ?? []);
  for (const u of D.U) {
    const has = ugroups(u).includes(g[0]);
    if (want.has(u.id) && !has) u.groups = [...ugroups(u), g[0]].join(", ");
    else if (!want.has(u.id) && has) u.groups = ugroups(u).filter((x) => x !== g[0]).join(", ");
  }
  g[2] = D.U.filter((u) => ugroups(u).includes(g[0])).length;
  return groupRow(g);
};

const deleteGroup: Computed = (ctx): ActionResult => {
  const g = localGroup(ctx);
  const name = g[0];
  D.groups.splice(D.groups.indexOf(g), 1);
  for (const w of D.departments) w.groups = w.groups.filter((x) => x !== name);
  for (const u of D.U) if (ugroups(u).includes(name)) u.groups = ugroups(u).filter((x) => x !== name).join(", ");
  for (const k of Object.keys(D.audience)) D.audience[k] = audOf(k).filter((x) => x !== name);
  for (const c of D.collections) colAcc(c[0]).groups = colAcc(c[0]).groups.filter((x) => x !== name);
  dropGroupPerms(name);
  return { ok: true, message: `${name} deleted · recorded in audit log` };
};

// ---------- feature permissions and effective access ----------

function matrix(kind: "f" | "m"): PermissionRow[] {
  const rows = kind === "f" ? features() : modelAccess();
  const def = defaultPerm()[kind];
  return rows.map((r, i) => ({
    name: r[0],
    allStaff: def[i] ?? false,
    groups: Object.fromEntries(D.groups.map((g) => [g[0], fpOf(g[0])[kind][i] ?? false])),
  }));
}

const getFeaturePermissions: Computed = (): FeaturePermissionsView => ({
  features: matrix("f"),
  models: matrix("m"),
  groups: groupsByDept(D.groups).flatMap(([d, gs]) => gs.map((g) => ({ id: slug(g[0]), name: g[0], department: d, members: g[2] }))),
  people: D.U.map(choice),
});

const updateFeaturePermissions: Computed = (ctx) => {
  const { changes = [] } = bodyOf<FeaturePermissionsUpdate>(ctx);
  for (const c of changes) {
    const kind = c.kind === "model" ? "m" : "f";
    const i = (kind === "f" ? features() : modelAccess()).findIndex((r) => r[0] === c.name);
    if (i < 0) throw new Problem(422, "unknown_permission", `No feature or model called ${c.name}.`);
    if (c.group !== null && !D.groups.some((g) => g[0] === c.group)) throw new Problem(422, "unknown_group", `No group ${c.group}.`);
    (c.group === null ? defaultPerm() : fpOf(c.group))[kind][i] = c.on;
  }
  return getFeaturePermissions(ctx);
};

function personById(id: string): Person {
  const u = D.people[id];
  if (!u) throw new Problem(404, "not_found", `No user ${id}.`);
  return u;
}

export function effectiveAccess(u: Person): EffectiveAccess {
  const e = effAccess(u);
  return {
    userId: u.id,
    name: u.name,
    groups: e.groups,
    templates: e.templates,
    assistants: e.assistants.map((x) => ({ id: x.a.id, name: x.a.name, via: x.via })),
    features: e.features,
    models: e.models,
    collections: e.collections.map((c) => ({ name: c.name, on: c.on, via: c.via, confidential: c.conf })),
    roles: e.roles.map((r) => ({ role: r[1], scope: r[2], expires: r[3] })),
  };
}

const getEffectiveAccess: Computed = (ctx) => effectiveAccess(personById(ctx.params.userId ?? ""));

// ---------- departments ----------

function deptRow(w: Department): DepartmentRow {
  return {
    id: slug(w.name),
    name: w.name,
    groups: [...w.groups],
    members: deptMembers(w),
    admin: w.admin,
    assistants: deptAssistants(w),
    connectors: [...w.conn],
    budget: w.budget,
  };
}

function deptById(id: string): Department {
  const w = D.departments.find((x) => slug(x.name) === id);
  if (!w) throw new Problem(404, "not_found", `No department ${id}.`);
  return w;
}

const listDepartments: Computed = (): DepartmentsView => {
  const items = D.departments.map(deptRow);
  return {
    items,
    total: items.length,
    peopleCovered: items.reduce((n, w) => n + w.members, 0),
    groups: D.groups.map((g) => ({ name: g[0], members: g[2], department: deptOfGroup(g[0]) || null })),
    unmappedGroups: D.groups.filter((g) => !deptOfGroup(g[0])).map((g) => g[0]),
    people: Object.values(D.people).map((p) => p.name),
  };
};

const createDepartment: Computed = (ctx) => {
  const body = bodyOf<DepartmentCreate>(ctx);
  const name = (body.name ?? "").trim() || "New department";
  if (D.departments.some((w) => w.name.toLowerCase() === name.toLowerCase())) {
    throw new Problem(409, "department_exists", `There is already a department called ${name}.`);
  }
  const w: Department = { name, groups: [], admin: body.admin || "Not set", asst: [], conn: [], budget: "—" };
  D.departments.push(w);
  if (!db.DEPTS.includes(name)) db.DEPTS.push(name);
  if (body.group && D.groups.some((g) => g[0] === body.group)) moveGroup(body.group, name);
  return deptRow(w);
};

const updateDepartment: Computed = (ctx) => {
  const w = deptById(ctx.params.departmentId ?? "");
  const body = bodyOf<DepartmentUpdate>(ctx);
  if (body.groups) {
    const known = new Set(D.groups.map((g) => g[0]));
    const want = body.groups.filter((g) => known.has(g));
    for (const g of w.groups.filter((x) => !want.includes(x))) moveGroup(g, null);
    for (const g of want) if (!w.groups.includes(g)) moveGroup(g, w.name);
  }
  return deptRow(w);
};

export const access: Record<string, Computed> = {
  "access.listGroups": listGroups,
  "access.getGroup": getGroup,
  "access.updateGroup": updateGroup,
  "access.createGroup": createGroup,
  "access.setGroupMembers": setGroupMembers,
  "access.deleteGroup": deleteGroup,
  "access.getFeaturePermissions": getFeaturePermissions,
  "access.updateFeaturePermissions": updateFeaturePermissions,
  "access.getEffectiveAccess": getEffectiveAccess,
  "access.listDepartments": listDepartments,
  "access.createDepartment": createDepartment,
  "access.updateDepartment": updateDepartment,
};
