// The demo organisation behind the mock API: one shared, in-memory model that every computed
// mock endpoint reads and changes, so an edit on one page shows on every other page (as in the
// utinix-admin design prototype). seed.json is the prototype's data, exported once from it.
// Mock only: loaded with the mock server, never in a live build.
import seedJson from "./seed.json";

/** [name, source, members, scope] */
export type GroupTuple = [string, string, number, string];
/** [name, description, rule, groups] */
export type TemplateTuple = [string, string, string, number];
/** [name, department, owner user id, documents, chunks, sync, last sync, health %, source] */
export type CollectionTuple = [string, string, string, number, number, string, string, number, string];
/** [user id, role, scope, expires] */
export type RoleAssignTuple = [string, string, string, string];

export interface Person {
  id: string;
  name: string;
  short: string;
  email: string;
  dept: string;
  office: string;
  grade: string;
  role: string;
  groups: string;
  last: string;
  status: string;
  mfa: boolean;
  color: [string, string];
  src: string;
}

export interface Department {
  name: string;
  groups: string[];
  admin: string;
  asst: string[];
  conn: string[];
  budget: string;
}

export interface Assistant {
  id: string;
  name: string;
  dept: string;
  ver?: number;
  changed?: string;
  status: string;
  owner: string;
  users: number;
  score: number;
  desc: string;
}

export interface Seed {
  D: {
    me: { id: string; name: string; short: string; email: string; role: string; dept: string };
    people: Record<string, Person>;
    U: Person[];
    groups: GroupTuple[];
    templates: TemplateTuple[];
    departments: Department[];
    assistants: Assistant[];
    audience: Record<string, string[]>;
    collections: CollectionTuple[];
    roleAssign: RoleAssignTuple[];
    [key: string]: unknown;
  };
  DEPTS: string[];
}

/** A fresh copy of the seed, so edits never touch the imported module. */
export const db: Seed = structuredClone(seedJson as unknown as Seed);
export const D = db.D;
// In the prototype D.U and D.people hold the same objects; JSON split them, so join them again.
D.U = D.U.map((u) => D.people[u.id] ?? u);

// ---------- departments and groups (prototype p12, p15) ----------

export const deptOfGroup = (g: string): string => D.departments.find((w) => w.groups.includes(g))?.name ?? "";
export const grpMembers = (g: string): number => D.groups.find((x) => x[0] === g)?.[2] ?? 0;
export const deptMembers = (w: Department): number => w.groups.reduce((n, g) => n + grpMembers(g), 0);
export const audOf = (id: string): string[] => (D.audience[id] ??= []);
export const asstForGroup = (g: string): Assistant[] => D.assistants.filter((a) => audOf(a.id).includes(g));

/** Assistants a department's members can use: its own, plus any rolled out to one of its groups. */
export function deptAssistants(w: Department): string[] {
  const names = new Set<string>();
  for (const a of D.assistants) if (a.dept === w.name || audOf(a.id).some((g) => w.groups.includes(g))) names.add(a.name);
  return [...names];
}

/** Moves a group into a department (a group belongs to at most one). */
export function moveGroup(group: string, to: string | null) {
  for (const w of D.departments) w.groups = w.groups.filter((g) => g !== group);
  if (to) D.departments.find((w) => w.name === to)?.groups.push(group);
}

export const personName = (id: string): string => D.people[id]?.name ?? id;
