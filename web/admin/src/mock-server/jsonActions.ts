// Actions on pages still answered from src/mocks/*.json: each changes that page's data (in memory,
// until reload) and says what happened, in the prototype's words. Without an entry here an action
// would only answer "<button>: done".
import type { ActionResult } from "../api/types/common";

type Json = Record<string, unknown>;
type Row = Json & { id?: string };
/** Reads a mock file's live, editable copy. */
export type Load = (file: string) => unknown;
type Effect = (load: Load, params: Record<string, string>, body: unknown) => ActionResult | (ActionResult & Json);

const ok = (message: string): ActionResult => ({ ok: true, message });
const items = (load: Load, file: string): Row[] => {
  const d = load(file) as { items?: Row[] } | undefined;
  return d?.items ?? [];
};
const setStat = (load: Load, file: string, label: string, value: string) => {
  const d = load(file) as { stats?: { label: string; value: string }[] } | undefined;
  const s = d?.stats?.find((x) => x.label === label);
  if (s) s.value = value;
};
const removeWhere = (list: Row[], pred: (r: Row) => boolean): number => {
  let n = 0;
  for (let i = list.length - 1; i >= 0; i--) if (pred(list[i] ?? {})) { list.splice(i, 1); n++; }
  return n;
};

const HITS = [
  { source: "HR Leave Rules 2024 · Cl. 11.2 · p. 31", score: 0.91, note: "Current", included: true },
  { source: "Office Order 14/2024 · p. 2", score: 0.84, note: "", included: true },
  { source: "HR Leave Rules 2019 · Cl. 9.4", score: 0.79, note: "Replaced – excluded", included: false },
  { source: "Contract staff list with Aadhaar.xlsx", score: 0.41, note: "Hidden: sensitive", included: false },
];

export const jsonActions: Record<string, Effect> = {
  "access.syncNow": () => ok("Directory sync started · groups and members refresh in a few minutes"),
  "access.syncPermissions": () => ok("Permission sync started for all collections"),
  "access.testSign": () => ok("Test sign-in succeeded for arjun.kumar"),
  "access.endSession": (load, p) => {
    const list = items(load, "access/sessions.list.json");
    const row = list.find((r) => r.id === p.id);
    removeWhere(list, (r) => r.id === p.id);
    const high = list.filter((r) => r.risk === "High").length;
    setStat(load, "access/sessions.summary.json", "High risk", String(high));
    return ok(`${typeof row?.person === "string" ? row.person : "The person"} signed out of that session · they sign in again to continue`);
  },
  "access.endHighRiskSessions": (load) => {
    const n = removeWhere(items(load, "access/sessions.list.json"), (r) => r.risk === "High");
    setStat(load, "access/sessions.summary.json", "High risk", "0");
    return ok(n ? `All high-risk sessions ended (${String(n)})` : "No high-risk sessions to end");
  },
  "knowledge.exportAction": () => ok("Content gaps exported as CSV"),
  "knowledge.assignGap": (load, p) => {
    const row = items(load, "knowledge/gaps.list.json").find((r) => r.id === p.id);
    const cause = typeof row?.likelyCause === "string" ? row.likelyCause : "";
    if (row && !cause.includes("Sent to owner")) row.likelyCause = `${cause} · Sent to owner today`;
    return ok(`Sent to ${typeof row?.owner === "string" ? row.owner : "the collection owner"} with the questions people asked`);
  },
  "knowledge.testSave": () => ok("Settings sent to Proof · retrieval hit rate re-tested"),
  "knowledge.scanNow": () => ok("Scan started across 8 collections"),
  "knowledge.search": (load) => {
    const s = (load("knowledge/retrieval.summary.json") as { settings?: { as?: string } } | undefined)?.settings;
    const as = (s?.as ?? "Priya Sen · Commercial").split(" · ")[0] ?? "";
    return { ok: true, message: `Searched as ${as}`, as, hits: HITS };
  },
};
