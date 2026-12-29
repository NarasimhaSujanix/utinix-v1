// Connectors and their tools (prototype conn.js and p18.js, 22 Dec 2026): the Connectors list and
// each connector's page, All tools, giving connectors to assistants, agents and people, the agents'
// connector page and a person's connectors, answered from ../model/connectors.
import type { ActionResult } from "../../api/types/common";
import type {
  AgentConnectorsView,
  ConnectRequest,
  ConnectResult,
  ConnectorListRow,
  ConnectorSummary,
  ConnectorsView,
  ConnectorUpdate,
  ConnectorView,
  GiveOptions,
  GrantRemove,
  GrantRow,
  GrantSet,
  GrantTarget,
  GrantsView,
  PersonConnectors,
  Tool,
  ToolListRow,
  ToolsOn,
  ToolsView,
  ToolUpdate,
} from "../../api/types/connectors";
import catalogJson from "../model/catalog.json";
import { effAccess, gDept, groupsByDept, ugroups } from "../model/access";
import {
  AGENT_GRANTS,
  ASST_GRANTS,
  CONNS,
  NEXT_FOUND,
  PEOPLE_GRANTS,
  agentById,
  agentGrants,
  agentRule,
  asstGrants,
  connAgentIds,
  connAsstIds,
  connById,
  connHealth,
  connPeopleGrants,
  connUse,
  delGrant,
  discover,
  getGrant,
  grantTools,
  identLabel,
  isPeople,
  mkTool,
  removeConnector,
  setGrant,
  targetLabel,
  targetPeople,
  toolRule,
  type Conn,
  type Grant,
} from "../model/connectors";
import { D, personName } from "../model/db";
import { ksColls, ksrc } from "../model/knowSources";
import { Problem, bodyOf, slug, type Computed } from "./types";

const CATALOG = catalogJson as unknown as Record<string, { items: [string, string[]][] }>;
const ok = (message: string): ActionResult => ({ ok: true, message });
const KINDS = { read: "Read", write: "Write", risky: "Risky" } as const;
/** name, category, kinds, health, sync, runs as, writes */
type InstalledTuple = [string, string, string[], string, string, string, string];
/** name, address, tools, health, review, available to */
type McpTuple = [string, string, number, string, string, string];

const withRule = (t: Tool): Tool => ({ ...t, rule: toolRule(t) });

function mustConn(id: string | undefined): Conn {
  const c = connById(id);
  if (!c) throw new Problem(404, "not_found", "No such connector.");
  return c;
}

const summary = (c: Conn): ConnectorSummary => ({ id: c.id, name: c.name, short: c.short, category: c.cat, identity: c.ident, identityLabel: identLabel(c), custom: c.custom, pending: c.pending, health: connHealth(c) });

/** A shared account given with all tools to more than 500 people reaches everything that account can. */
/** Tool connectors whose system is also read into collections (prototype ksConnCard). */
const KS_OF: Record<string, string> = { sp: "sharepoint", eoffice: "eoffice", snow: "snow" };
function knowledgeSourceOf(id: string): { readsWith: string; collections: string[] } | null {
  const k = KS_OF[id];
  const s = k ? ksrc()[k] : undefined;
  if (!k || !s) return null;
  return { readsWith: s.on ? s.acct : "Not set up", collections: ksColls(k).map(([c]) => c[0]) };
}
const sharedRisk = (c: Conn, to: GrantTarget) => c.ident === "service" && isPeople(to) && targetPeople(to) > 500;

function validTarget(to: string | undefined): GrantTarget {
  const t = to ?? "";
  const ok2 =
    t === "all" ||
    (t.startsWith("group:") && D.groups.some((g) => g[0] === t.slice(6))) ||
    (t.startsWith("user:") && Boolean(D.people[t.slice(5)])) ||
    (t.startsWith("assistant:") && D.assistants.some((a) => a.id === t.slice(10))) ||
    (t.startsWith("agent:") && Boolean(agentById(t.slice(6))));
  if (!ok2) throw new Problem(422, "target", "Choose an assistant, an agent, all staff, a group or a person.");
  return t;
}

function grantRow(to: GrantTarget, g: Grant): GrantRow {
  const c = mustConn(g.c);
  const ag = to.startsWith("agent:") ? agentById(to.slice(6)) : undefined;
  const chosen = g.tools === "all" ? c.tools : c.tools.filter((t) => g.tools.includes(t.id));
  const tools = (ag ? chosen : chosen.filter((t) => t.on)).map((t) => ({ id: t.id, name: t.name, kind: t.kind, on: t.on, rule: ag ? agentRule(ag, t) : toolRule(t) }));
  let note = "";
  if (to.startsWith("group:")) note = gDept(to.slice(6));
  else if (to.startsWith("assistant:")) note = D.assistants.find((a) => a.id === to.slice(10))?.status ?? "";
  else if (ag) note = `L${String(ag[4])}`;
  return { to, label: targetLabel(to), note, people: targetPeople(to), connector: summary(c), all: g.tools === "all", tools, offCount: g.tools === "all" ? 0 : g.tools.length - grantTools(g).length };
}

// ---------- Integrations › Connectors ----------

const listConnectors: Computed = (): ConnectorsView => {
  const byInst = (n: string) => CONNS.find((c) => c.inst === n);
  const fresh = CONNS.flatMap((c) => c.tools.filter((t) => t.fresh && !t.on).map(() => c.name));
  const row = (c: Conn, mcp: boolean): ConnectorListRow => ({
    id: c.id, name: c.name, short: c.short, connectorId: c.id, installedId: null, mcp,
    tools: `${String(c.tools.filter((t) => t.on).length)} of ${String(c.tools.length)} on`,
    hasNewTools: c.tools.some((t) => t.fresh && !t.on), runsAs: identLabel(c), givenTo: connUse(c), health: connHealth(c),
  });
  const installed = (D.installed as InstalledTuple[]).map((r): ConnectorListRow => {
    const c = byInst(r[0]);
    if (c) return row(c, false);
    const kind = r[2].includes("Sign-in") ? "Sign-in only" : r[2].includes("Export") ? "Log export" : "Knowledge source";
    return { id: slug(r[0]), name: r[0], short: "", connectorId: null, installedId: slug(r[0]), mcp: false, tools: kind, hasNewTools: false, runsAs: r[5], givenTo: "—", health: r[3] };
  });
  const mcp = (D.mcp as McpTuple[]).flatMap((m) => {
    const c = byInst(m[0]);
    return c ? [row(c, true)] : [];
  });
  const shown = new Set([...installed, ...mcp].map((r) => r.connectorId));
  const mcpIds = new Set((D.mcp as McpTuple[]).map((m) => byInst(m[0])?.id));
  const others = ["oracle", "pbi", "jira", ...CONNS.map((c) => c.id)].flatMap((id) => {
    const c = CONNS.find((x) => x.id === id);
    if (!c || shown.has(c.id) || mcpIds.has(c.id)) return [];
    shown.add(c.id);
    return [row(c, false)];
  });
  const items = [...installed, ...others, ...mcp];
  return {
    stats: [
      { label: "Connectors", value: String(items.length), tone: "pri", icon: "plug" },
      { label: "Tools on", value: String(CONNS.reduce((s, c) => s + c.tools.filter((t) => t.on).length, 0)), tone: "ok", icon: "check" },
      { label: "Assistants with tools", value: String(Object.values(ASST_GRANTS).filter((l) => l.length).length), tone: "sec", icon: "chat" },
      { label: "New tools to review", value: String(fresh.length), tone: "warn", icon: "alert" },
    ],
    newTools: { count: fresh.length, connectors: [...new Set(fresh)] },
    items,
  };
};

const getConnector: Computed = (ctx): ConnectorView => {
  const c = mustConn(ctx.params.connectorId);
  const people = connPeopleGrants(c.id).map((g) => grantRow(g.to, g));
  const risky = connPeopleGrants(c.id).filter((g) => sharedRisk(c, g.to) && g.tools === "all");
  return {
    connector: {
      ...summary(c), how: c.how, address: `https://${c.id}.internal.dspdcl.example`, credentials: "In the secrets vault · rotated Nov 30",
      callsToday: c.name.length * 137, newTools: c.newTools, lastCheck: c.lastCheck, usage: connUse(c),
    },
    tools: c.tools.map(withRule),
    assistants: connAsstIds(c.id).map((k) => grantRow(`assistant:${k}`, getGrant(`assistant:${k}`, c.id) as Grant)),
    people,
    agents: connAgentIds(c.id).map((k) => grantRow(`agent:${k}`, getGrant(`agent:${k}`, c.id) as Grant)),
    knowledgeSource: knowledgeSourceOf(c.id),
    sharedRisk: risky.length ? `${c.name} uses a shared account and ${risky.map((g) => targetLabel(g.to)).join(", ")} ${risky.length === 1 ? "has" : "have"} all its tools. Each person reaches everything that account can, limited to their office and department.` : null,
  };
};

const updateConnector: Computed = (ctx): ActionResult => {
  const c = mustConn(ctx.params.connectorId);
  const b = bodyOf<ConnectorUpdate>(ctx);
  if (b.newTools) {
    if (b.newTools === "auto-read" && c.custom) throw new Problem(422, "custom", "Custom MCP servers always have their new tools reviewed.");
    c.newTools = b.newTools;
    return ok(b.newTools === "auto-read" ? "New read tools will turn on automatically" : "New tools will wait for review");
  }
  if (b.identity) {
    if (b.identity === c.ident) return ok("No change");
    c.ident = b.identity;
    return ok(`${c.name} now uses a ${b.identity === "user" ? "user-level account (each person’s own sign-in)" : "service-level account, limited to office and department"}`);
  }
  throw new Problem(422, "nothing", "Nothing to change.");
};

const disconnect: Computed = (ctx): ActionResult => {
  const c = mustConn(ctx.params.connectorId);
  removeConnector(c);
  const i = (D.installed as InstalledTuple[]).findIndex((r) => r[0] === c.inst);
  if (i >= 0) (D.installed as InstalledTuple[]).splice(i, 1);
  const j = (D.mcp as McpTuple[]).findIndex((m) => m[0] === c.inst);
  if (j >= 0) (D.mcp as McpTuple[]).splice(j, 1);
  return ok(`${c.name} disconnected · recorded in audit log`);
};

const discoverTools: Computed = (ctx): ActionResult => {
  const c = mustConn(ctx.params.connectorId);
  c.lastCheck = "just now";
  const next = NEXT_FOUND[c.id];
  if (!next || c.tools.some((t) => t.id === `${c.id}.${next[0]}`)) return ok("No new tools since the last check");
  const t = mkTool(c.id, `${c.id}.${next[0]}`, next[1], next[2]);
  const auto = c.newTools === "auto-read" && t.kind === "read" && !c.custom;
  t.on = auto;
  if (!auto) t.fresh = "Found today";
  c.tools.push(t);
  return ok(auto ? `New read tool “${t.name}” found and turned on · given to everyone who has all tools` : `New tool “${t.name}” found · it stays off until you review it`);
};

const updateTool: Computed = (ctx): ActionResult => {
  const c = mustConn(ctx.params.connectorId);
  const t = c.tools.find((x) => x.id === ctx.params.toolId);
  if (!t) throw new Problem(404, "not_found", "No such tool.");
  const b = bodyOf<ToolUpdate>(ctx);
  if (b.on !== undefined) {
    t.on = b.on;
    // Turning on the first tool of a submitted server is its review.
    if (t.on) c.pending = false;
    if (t.on) t.fresh = null;
    return ok(`${t.name} ${t.on ? "on" : "off"} everywhere · recorded in audit log`);
  }
  if (b.confirm !== undefined) {
    if (t.kind === "risky" && !b.confirm) throw new Problem(422, "risky", "Risky tools always ask first.");
    if (t.kind === "read") throw new Problem(422, "read", "Read tools never ask.");
    t.confirm = b.confirm;
    return ok(`${t.name}: ${t.confirm ? "asks the person first" : "runs without asking"}`);
  }
  if (b.unattended !== undefined) {
    if (t.kind !== "write") throw new Problem(422, "kind", "Only writes can run unattended. Risky tools never can.");
    t.unattended = b.unattended;
    return ok(`${t.name}: ${t.unattended ? "level 3–4 agents may run it within its limit" : "agents always ask their owner first"}`);
  }
  if (b.limit !== undefined || b.masked !== undefined) {
    if (b.limit !== undefined) {
      if (!Number.isInteger(b.limit) || b.limit < 1 || b.limit > 10000) throw new Problem(422, "limit", "Set a daily limit from 1 to 10,000.");
      t.limit = b.limit;
    }
    if (b.masked) t.masked = b.masked;
    return ok(`${t.name} saved`);
  }
  throw new Problem(422, "nothing", "Nothing to change.");
};

const listTools: Computed = (ctx): ToolsView => {
  const kind = ctx.query.get("kind") ?? "All";
  const cf = ctx.query.get("connector") ?? "All connectors";
  const q = (ctx.query.get("q") ?? "").toLowerCase();
  const givenTo = (t: Tool) => {
    const has = (g: Grant) => g.c === t.connectorId && (g.tools === "all" || g.tools.includes(t.id));
    const a = Object.values(ASST_GRANTS).filter((l) => l.some(has)).length;
    const p = PEOPLE_GRANTS.filter(has);
    const bits = [a ? `${String(a)} assistant${a === 1 ? "" : "s"}` : "", p.some((g) => g.to === "all") ? "All staff" : p.length ? `${String(p.length)} ${p.length === 1 ? "group or person" : "groups or people"}` : ""].filter(Boolean);
    return bits.join(" · ") || "—";
  };
  const items: ToolListRow[] = CONNS.flatMap((c) => c.tools.map((t) => ({ ...withRule(t), connectorName: c.name, givenTo: givenTo(t) }))).filter(
    (t) => (kind === "All" || (kind === "New" ? t.fresh !== null && !t.on : KINDS[t.kind] === kind)) && (cf === "All connectors" || t.connectorName === cf) && (!q || `${t.name} ${t.connectorName}`.toLowerCase().includes(q)),
  );
  return { items, connectors: CONNS.map((c) => c.name) };
};

// ---------- giving connectors ----------

const listGrants: Computed = (ctx): GrantsView => {
  const to = validTarget(ctx.query.get("to") ?? undefined);
  const list = to.startsWith("assistant:") ? asstGrants(to.slice(10)) : to.startsWith("agent:") ? agentGrants(to.slice(6)) : PEOPLE_GRANTS.filter((g) => g.to === to);
  return {
    to,
    label: targetLabel(to),
    items: list.filter((g) => connById(g.c)).map((g) => grantRow(to, g)),
    fromAllStaff: to.startsWith("group:") ? PEOPLE_GRANTS.filter((g) => g.to === "all").map((g) => connById(g.c)?.name ?? g.c) : [],
  };
};

const setGrantH: Computed = (ctx): ActionResult => {
  const b = bodyOf<GrantSet>(ctx);
  const to = validTarget(b.to);
  const c = mustConn(b.connectorId);
  if (c.pending) throw new Problem(409, "pending", "Review the server before giving it to anyone.");
  const tools = b.tools ?? "all";
  if (tools !== "all") {
    if (!tools.length) throw new Problem(422, "none", "Pick at least one tool.");
    if (tools.some((id) => !c.tools.some((t) => t.id === id && t.on))) throw new Problem(422, "off", "Only tools that are on can be given.");
  }
  const isNew = setGrant(to, c.id, tools);
  return ok(`${c.name} ${isNew ? "given to" : "updated for"} ${targetLabel(to)} · ${tools === "all" ? "all tools" : `${String(tools.length)} tool${tools.length === 1 ? "" : "s"}`} · recorded in audit log`);
};

const removeGrantH: Computed = (ctx): ActionResult => {
  const b = bodyOf<GrantRemove>(ctx);
  const to = validTarget(b.to);
  const c = mustConn(b.connectorId);
  if (!getGrant(to, c.id)) throw new Problem(404, "not_given", `${targetLabel(to)} does not have ${c.name}.`);
  delGrant(to, c.id);
  return ok(`${c.name} removed from ${targetLabel(to)} · recorded in audit log`);
};

const getGiveOptions: Computed = (ctx): GiveOptions => {
  const usable = CONNS.filter((c) => !c.pending);
  const c = connById(ctx.query.get("connectorId") ?? undefined) ?? usable[0];
  const to = ctx.query.get("to") ?? "";
  const ex = c && to ? getGrant(to, c.id) : undefined;
  return {
    connectors: usable.map((x) => ({ id: x.id, name: x.name })),
    assistants: D.assistants.map((a) => ({ to: `assistant:${a.id}`, label: `${a.name} · ${a.status}` })),
    people: [
      { group: "Everyone", options: [{ to: "all", label: "All staff (6,940)" }] },
      ...groupsByDept(D.groups).map(([d, gs]) => ({ group: d, options: gs.map((g) => ({ to: `group:${g[0]}`, label: `${g[0]} (${g[2].toLocaleString("en-IN")})` })) })),
      { group: "People", options: D.U.map((u) => ({ to: `user:${u.id}`, label: `${u.name} · ${u.dept}` })) },
    ],
    tools: c ? c.tools.map((t) => ({ id: t.id, name: t.name, kind: t.kind, on: t.on, rule: toolRule(t), given: ex ? t.on && (ex.tools === "all" || ex.tools.includes(t.id)) : t.on && t.kind === "read" })) : [],
    existing: ex ? { all: ex.tools === "all", count: ex.tools === "all" ? c?.tools.filter((t) => t.on).length ?? 0 : ex.tools.length } : null,
    warning: c && to && sharedRisk(c, to) ? `${c.name} uses a shared account. All tools to ${targetPeople(to).toLocaleString("en-IN")} people means each of them can reach everything that account can, limited only to their office and department. Consider read tools only.` : null,
    note: c?.ident === "user" ? `Runs with each person’s own sign-in, so ${c.name}’s own permissions apply. Nobody has to connect anything.` : null,
  };
};

// ---------- connecting a new system ----------

const connectH: Computed = (ctx): ConnectResult => {
  const b = bodyOf<ConnectRequest>(ctx);
  const name = (b.name ?? "").trim();
  if (!name) throw new Problem(422, "name", "Name the system.");
  let url: URL;
  try {
    url = new URL((b.address ?? "").trim());
  } catch {
    throw new Problem(422, "address", "Give the address inside your network, starting https://");
  }
  if (url.protocol !== "https:") throw new Problem(422, "https", "Connections must use https.");
  if (CONNS.some((c) => c.inst === name || c.name === name)) throw new Problem(409, "exists", `${name} is already connected.`);
  const custom = Boolean(b.custom);
  const id = `${name.toLowerCase().replace(/[^a-z0-9]+/g, "").slice(0, 12)}${String(CONNS.length + 1)}`;
  const kinds = custom ? ["Lookup", "Actions"] : (findCatalogKinds(name) ?? ["Lookup"]);
  const tools = discover(name, kinds.includes("Actions"), kinds.includes("Notify")).map(([n, does], i) => {
    const t = mkTool(id, `${id}.${String(i)}`, n, does);
    if (custom) {
      t.on = false;
      t.fresh = "Waiting for first review";
    }
    return t;
  });
  const ident = b.identity === "service" ? "service" : "user";
  CONNS.push({
    id, name, inst: name, short: name.replace(/[^A-Za-z ]/g, "").split(/\s+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 3).toUpperCase() || "C",
    cat: custom ? "Custom MCP" : (b.category ?? "Other"), ident, how: ident === "user" ? "The person’s own sign-in (single sign-on)" : "Shared account, limited to the person’s office and department",
    custom, pending: false, newTools: custom ? "review" : (b.newTools ?? "review"), lastCheck: "just now", tools,
  });
  if (custom) (D.mcp as McpTuple[]).push([name, url.href.replace(/\/$/, ""), tools.length, "Healthy", "Reviewed today", "—"]);
  else (D.installed as InstalledTuple[]).push([name, b.category ?? "Other", kinds, "Healthy", "Live", ident === "user" ? "As signed-in user" : "Service account", tools.some((t) => t.kind !== "read") ? "Approval" : "—"]);
  return {
    connectorId: id,
    tools: tools.map(withRule),
    message: `Found ${String(tools.length)} tools and sorted them. ${custom ? "This is a custom server, so every tool starts off until you review it." : "Read tools are on, writes will ask the person first, risky ones are off."}`,
  };
};

/** What a catalogue entry says the system can do (Search, Lookup, Actions, Notify, …). */
const findCatalogKinds = (name: string): string[] | undefined => {
  for (const cat of Object.values(CATALOG)) {
    const item = cat.items.find((x) => x[0] === name);
    if (item) return item[1];
  }
  return undefined;
};

const setToolsOnH: Computed = (ctx): ActionResult => {
  const c = mustConn(ctx.params.connectorId);
  const on = new Set(bodyOf<ToolsOn>(ctx).on ?? []);
  for (const t of c.tools) {
    t.on = on.has(t.id);
    if (t.on) t.fresh = null;
  }
  return ok(`${c.name} connected · ${String(on.size)} tools on. Now give it to an assistant or people.`);
};

// ---------- agents and people ----------

const getAgentConnectors: Computed = (): AgentConnectorsView => ({
  agents: (D.agentsA as [string, string, string, string, number][]).map((ag) => ({
    id: ag[0], name: ag[1], level: ag[4], owner: personName(ag[3]),
    connectors: (AGENT_GRANTS[ag[0]] ?? []).map((g) => `${connById(g.c)?.name ?? g.c} (${g.tools === "all" ? "all" : String(g.tools.length)})`).join(", ") || "—",
  })),
  writes: CONNS.flatMap((c) => c.tools.filter((t) => t.kind === "write").map((t) => ({ id: t.id, connectorId: c.id, name: t.name, connector: c.name, limit: t.limit, unattended: t.unattended }))),
});

const getPersonConnectors: Computed = (ctx): PersonConnectors => {
  const u = D.people[ctx.params.userId ?? ""];
  if (!u) throw new Problem(404, "not_found", "No such person.");
  const targets = ["all", `user:${u.id}`, ...ugroups(u).map((g) => `group:${g}`)];
  const own = new Map<string, { connector: string; tools: Set<string>; via: Set<string> }>();
  for (const g of PEOPLE_GRANTS.filter((x) => targets.includes(x.to))) {
    const c = connById(g.c);
    const tools = grantTools(g);
    if (!c || !tools.length) continue;
    const o = own.get(c.id) ?? { connector: c.name, tools: new Set<string>(), via: new Set<string>() };
    tools.forEach((t) => o.tools.add(t.name));
    o.via.add(g.to.startsWith("user:") ? "Given to them directly" : targetLabel(g.to));
    own.set(c.id, o);
  }
  return {
    own: [...own.values()].map((o) => ({ connector: o.connector, tools: [...o.tools], via: [...o.via] })),
    inAssistants: effAccess(u).assistants
      .map((x) => ({ x, l: asstGrants(x.a.id) }))
      .filter(({ l }) => l.length)
      .map(({ x, l }) => ({ assistantId: x.a.id, assistant: x.a.name, connectors: l.map((g) => `${connById(g.c)?.name ?? g.c} (${g.tools === "all" ? "all" : String(grantTools(g).length)})`).join(", ") })),
    direct: PEOPLE_GRANTS.filter((g) => g.to === `user:${u.id}`).map((g) => ({ connectorId: g.c, connector: connById(g.c)?.name ?? g.c })),
  };
};

export const connectorHandlers: Record<string, Computed> = {
  "connectors.listConnectors": listConnectors,
  "connectors.connect": connectH,
  "connectors.getConnector": getConnector,
  "connectors.updateConnector": updateConnector,
  "connectors.disconnect": disconnect,
  "connectors.discoverTools": discoverTools,
  "connectors.setToolsOn": setToolsOnH,
  "connectors.updateTool": updateTool,
  "connectors.listTools": listTools,
  "connectors.listGrants": listGrants,
  "connectors.setGrant": setGrantH,
  "connectors.removeGrant": removeGrantH,
  "connectors.getGiveOptions": getGiveOptions,
  "connectors.getAgentConnectors": getAgentConnectors,
  "connectors.getPersonConnectors": getPersonConnectors,
};
