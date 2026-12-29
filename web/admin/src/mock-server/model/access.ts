// The access model every Users & access page reads (prototype p16): directory group → department
// → assistants (rollout audience), features and models (feature permissions), document
// collections (document permissions), access template, admin roles.
import { D, audOf, db, deptOfGroup, type Assistant, type GroupTuple, type Person } from "./db";

export const CROSS = "Cross-department";

/** [name, per-column flags] as in the prototype's feature and model tables. */
type FlagRow = [string, number[]];
export interface Perm { f: boolean[]; m: boolean[] }
/** Who can find a collection: mirror the source's permissions, plus all staff, groups or named people,
 *  and whether people can search it in their own chats (prototype p19). */
export interface ColAccess { all: boolean; groups: string[]; tpl: string; named: string[]; mirror?: boolean; own?: boolean }

export const features = (): FlagRow[] => D.features as FlagRow[];
export const modelAccess = (): FlagRow[] => D.modelAccess as FlagRow[];
const fperm = (): Record<string, Perm> => D.fperm as Record<string, Perm>;
const colAccess = (): Record<string, ColAccess> => D.colAccess as Record<string, ColAccess>;
const grpTpl = (): Record<string, string> => D.grpTpl as Record<string, string>;

export const gDept = (g: string): string => deptOfGroup(g) || CROSS;
export const gRow = (g: string): GroupTuple | undefined => D.groups.find((x) => x[0] === g);
export const ugroups = (u: Person): string[] =>
  (u.groups || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
export const deptGrps = (d: string): string[] => D.departments.find((x) => x.name === d)?.groups ?? [];

/** Groups arranged by department, in the department list's order, cross-department last. */
export function groupsByDept(list: GroupTuple[]): [string, GroupTuple[]][] {
  const by = new Map<string, GroupTuple[]>();
  for (const g of list) {
    const d = gDept(g[0]);
    by.set(d, [...(by.get(d) ?? []), g]);
  }
  const order = [...db.DEPTS, CROSS];
  return [...by.entries()].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
}

export const tplOf = (g: string): string => grpTpl()[g] ?? "Corporate office";
export const setTpl = (g: string, t: string) => { grpTpl()[g] = t; };
export const tplGroups = (t: string): GroupTuple[] => D.groups.filter((g) => tplOf(g[0]) === t);

/** Forgets a deleted group's template and permissions. */
export function dropGroupPerms(g: string) {
  Reflect.deleteProperty(grpTpl(), g);
  Reflect.deleteProperty(fperm(), g);
}

export const defaultPerm = (): Perm => fperm()["*"] ?? { f: [], m: [] };
export function fpOf(g: string): Perm {
  const all = fperm();
  return (all[g] ??= { f: features().map(() => false), m: modelAccess().map(() => false) });
}

export function colAcc(name: string): ColAccess {
  const all = colAccess();
  const owner = D.collections.find((c) => c[0] === name)?.[1] ?? "";
  return (all[name] ??= { all: false, groups: deptGrps(owner), tpl: "Corporate office", named: [] });
}
export const colConf = (name: string): boolean => colAcc(name).tpl === "Confidential files";
export function colPeople(name: string): number {
  const a = colAcc(name);
  if (a.all) return 6940;
  return a.groups.reduce((s, g) => s + (gRow(g)?.[2] ?? 0), 0) + a.named.length;
}

export interface Via { name: string; on: boolean; via: string[] }
export interface EffAccess {
  groups: string[];
  assistants: { a: Assistant; via: string[] }[];
  features: Via[];
  models: Via[];
  collections: (Via & { conf: boolean })[];
  templates: string[];
  roles: [string, string, string, string][];
}

/** Everything a person can use right now, and which group or rule gives it. */
export function effAccess(u: Person): EffAccess {
  const gs = ugroups(u);
  const def = defaultPerm();
  const via = (onByDefault: boolean, test: (g: string) => boolean) => [...(onByDefault ? ["All staff (default)"] : []), ...gs.filter(test)];
  return {
    groups: gs,
    assistants: D.assistants
      .filter((a) => a.status !== "Not started")
      .map((a) => ({ a, via: audOf(a.id).filter((g) => gs.includes(g)) }))
      .filter((x) => x.via.length),
    features: features().map((f, i) => {
      const v = via(def.f[i] ?? false, (g) => fpOf(g).f[i] ?? false);
      return { name: f[0], on: v.length > 0, via: v };
    }),
    models: modelAccess().map((f, i) => {
      const v = via(def.m[i] ?? false, (g) => fpOf(g).m[i] ?? false);
      return { name: f[0], on: v.length > 0, via: v };
    }),
    collections: D.collections.map((c) => {
      const a = colAcc(c[0]);
      const v = a.named.includes(u.id) ? ["Named on the collection"] : a.all ? ["All staff"] : gs.filter((g) => a.groups.includes(g));
      return { name: c[0], on: v.length > 0, via: v, conf: colConf(c[0]) };
    }),
    templates: [...new Set(gs.map(tplOf))],
    roles: D.roleAssign.filter((r) => r[0] === u.id),
  };
}
