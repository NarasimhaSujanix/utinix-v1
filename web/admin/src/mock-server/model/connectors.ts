// Connectors and their tools (prototype conn.js and p18.js, 22 Dec 2026), shared by the
// Integrations, Assistants, Agents and Users & access handlers.
import type { GrantTarget, Tool, ToolKind } from "../../api/types/connectors";
import { D, personName } from "./db";

export interface Conn {
  id: string;
  name: string;
  /** Name in the installed list or MCP list, to join health. */
  inst: string;
  short: string;
  cat: string;
  ident: "user" | "service";
  how: string;
  custom: boolean;
  pending: boolean;
  newTools: "review" | "auto-read";
  lastCheck: string;
  tools: Tool[];
}

export interface Grant { c: string; tools: "all" | string[] }
export interface PeopleGrant extends Grant { to: GrantTarget }

/** Sorts a discovered operation by its name, as the discovery step does. */
export function classify(name: string): ToolKind {
  const n = name.toLowerCase();
  if (/delete|remove|refund|waive|adjust|change .*(detail|contact)|forward|journal|disconnect|bulk/.test(n)) return "risky";
  if (/create|send|post|save|draft|apply|close|update|raise|submit|assign|log an|book/.test(n)) return "write";
  return "read";
}

export function mkTool(connectorId: string, id: string, name: string, does: string, extra: Partial<Tool> = {}): Tool {
  const kind = extra.kind ?? classify(name);
  return { id, connectorId, name, does, kind, on: kind !== "risky", confirm: kind !== "read", unattended: false, limit: kind === "read" ? 100 : 20, masked: [], fresh: null, rule: "", ...extra };
}

type ToolSpec = [string, string, string, Partial<Tool>?];
const USER = "The person’s own sign-in (single sign-on)";

function conn(id: string, name: string, inst: string, short: string, cat: string, ident: Conn["ident"], how: string, tools: ToolSpec[], extra: Partial<Conn> = {}): Conn {
  return { id, name, inst, short, cat, ident, how, custom: false, pending: false, newTools: "review", lastCheck: "today 06:00", tools: tools.map(([tid, n, does, x]) => mkTool(id, `${id}.${tid}`, n, does, x)), ...extra };
}

export const CONNS: Conn[] = [
  conn("sapisu", "SAP IS-U", "SAP IS-U", "SAP", "Billing and consumers", "user", "SAP principal propagation from the person’s sign-in", [
    ["account", "Look up consumer account", "Finds a consumer by consumer or meter number.", { masked: ["Phone", "Email", "Aadhaar"] }],
    ["billing", "Billing history", "Reads the last 24 bills of one consumer."],
    ["mcrstatus", "Meter change request status", "Reads the status of meter change requests for a consumer."],
    ["mcr", "Raise meter change request", "Creates a meter change request, routed to the section officer.", { limit: 5 }],
    ["adjust", "Post bill adjustment", "Would post a credit or debit adjustment to a bill."],
    ["contact", "Change consumer contact details", "Would change the phone or email on a consumer account."],
  ]),
  conn("billingdb", "Billing DB replica", "PostgreSQL", "DB", "Billing and consumers", "service", "Read-only replica account, limited to the person’s office and department", [
    ["payments", "Payment history", "Reads payments and their channels for one consumer.", { masked: ["Bank account"] }],
    ["arrears", "Arrears list for an office", "Lists consumers with arrears above an amount in one office."],
    ["query", "Run a read-only report query", "Runs a SELECT on approved billing views; at most 10,000 rows.", { limit: 30 }],
  ]),
  conn("mdm", "Meter data management", "Meter data management systems", "MDM", "Billing and consumers", "service", "Read-only replica account, limited to the person’s office and department", [
    ["reads", "Meter reads and events", "Reads daily readings and tamper or power-off events for one meter."],
    ["tamper", "Tamper events in a section", "Lists tamper events in one section for a date range."],
  ]),
  conn("gis", "Esri ArcGIS", "Esri ArcGIS", "GIS", "Network and field", "service", "Read-only service account; network data is the same for everyone", [
    ["asset", "Find feeder and transformer", "Finds the feeder, transformer and pole for a consumer or location."],
    ["outages", "Outages on a feeder", "Lists current and planned outages on a feeder."],
  ]),
  conn("oms", "Outage management (vendor)", "Outage management (vendor)", "OMS", "Network and field", "service", "Vendor MCP server, service account limited to the person’s office", [
    ["status", "Outage status for an area", "Reads open outages and restoration estimates for an area."],
    ["planned", "Planned shutdowns", "Lists planned shutdowns for the next 7 days."],
    ["crew", "Crew on an outage", "Shows which crew is assigned and their last update."],
    ["log", "Log an outage", "Logs a new outage reported by a consumer or field staff."],
    ["close", "Close an outage", "Marks an outage as restored with the time and cause."],
  ], { custom: true }),
  conn("sf", "SAP SuccessFactors", "SAP SuccessFactors", "SF", "HR", "user", USER, [
    ["leave", "My leave balance", "Reads the person’s own leave balance."],
    ["payslip", "My latest payslip", "Reads the person’s own latest payslip.", { masked: ["Bank account", "PAN"] }],
    ["apply", "Apply for leave", "Submits a leave application for the person, to their reporting officer.", { limit: 3 }],
  ]),
  conn("eoffice", "NIC e-Office", "NIC e-Office", "eO", "Files and documents", "user", USER, [
    ["search", "Search files I can open", "Searches titles and notes of files the person can already open."],
    ["note", "Read the latest note", "Reads the latest note on one file."],
    ["draft", "Save a draft note", "Saves a draft note into a file the person holds. It never signs."],
    ["forward", "Forward a file", "Would move a file to another officer."],
  ]),
  conn("sp", "SharePoint Online", "SharePoint Online", "SP", "Files and documents", "user", USER, [
    ["search", "Search sites and libraries", "Searches documents the person can already open."],
    ["read", "Read a document", "Reads one document the person can open."],
  ]),
  conn("outlook", "Outlook and Exchange", "Microsoft Outlook and Exchange Online", "EX", "Email and calendar", "user", USER, [
    ["search", "Search my mail", "Finds emails in the person’s mailbox."],
    ["free", "Find free time", "Reads free and busy times of the person and invitees."],
    ["draft", "Draft an email", "Creates a draft in the person’s mailbox. They review and send it.", { confirm: false }],
    ["send", "Send an email", "Sends an email from the person’s mailbox.", { limit: 10 }],
    ["delete", "Delete an email", "Would delete an email."],
  ]),
  conn("teams", "Microsoft Teams", "Microsoft Teams", "TM", "Email and calendar", "user", USER, [
    ["search", "Search my messages", "Searches chats and channels the person belongs to."],
    ["post", "Post to a channel", "Posts a message to a channel the person belongs to."],
  ]),
  conn("snow", "ServiceNow", "ServiceNow", "SN", "IT and work tracking", "user", USER, [
    ["status", "My ticket status", "Reads the status of tickets the person raised."],
    ["kb", "Search the knowledge base", "Searches IT knowledge articles."],
    ["create", "Create a ticket", "Raises a ticket in the person’s name.", { unattended: true, limit: 5 }],
    ["close", "Close a ticket", "Closes a ticket the person raised."],
    ["delete", "Delete a ticket", "Would delete a ticket."],
  ]),
  conn("jira", "Jira", "Jira", "JR", "IT and work tracking", "user", USER, [
    ["search", "Search issues", "Finds issues in projects the person can see."],
    ["create", "Create an issue", "Creates an issue in a project the person can write to."],
  ]),
  conn("oracle", "Oracle EBS Finance", "Oracle EBS Finance", "ORA", "Finance", "user", USER, [
    ["gl", "Ledger balance", "Reads a general ledger balance for a period."],
    ["vendor", "Vendor payment status", "Reads invoice and payment status for a vendor."],
    ["journal", "Create a journal entry", "Would create a journal entry."],
  ]),
  conn("pbi", "Power BI", "Power BI", "BI", "Finance", "user", USER, [
    ["query", "Query a dataset", "Asks a question of a published dataset the person can see."],
    ["page", "Get a report page", "Returns a picture and the numbers of one report page."],
  ]),
  conn("sms", "SMS gateway", "SMS gateway (DLT registered)", "SMS", "Messaging", "service", "Gateway account; the consumer’s number is never shown", [
    ["send", "Send an approved SMS template", "Sends one DLT-approved template to the consumer’s registered number.", { masked: ["Phone"], limit: 50 }],
    ["status", "Delivery status", "Reads whether an SMS was delivered."],
  ]),
  conn("ocr", "OCR meter-read service", "OCR meter-read service", "OCR", "Billing and consumers", "service", "Custom MCP server, service account limited to the person’s office", [
    ["conf", "Read confidence by account", "Reads OCR confidence and flags for one account’s readings."],
    ["photo", "Meter photo", "Returns the meter photo for a reading."],
    ["correct", "Submit a reading correction", "Sends a corrected reading for re-billing review."],
    ["rerun", "Bulk re-run OCR", "Re-runs OCR on every reading in a cycle.", { kind: "risky", on: false, fresh: "Added by the server on Dec 18" }],
  ], { custom: true }),
  conn("capp", "Consumer app backend", "Consumer app backend", "CA", "Billing and consumers", "service", "Custom MCP server, submitted Dec 10", [
    ["profile", "Consumer app profile", "Reads a consumer’s app profile and preferences.", { on: false, fresh: "Waiting for first review" }],
    ["push", "Send a push notification", "Sends a notification to a consumer’s app.", { on: false, fresh: "Waiting for first review" }],
    ["tickets", "App complaints", "Lists complaints raised in the app.", { on: false, fresh: "Waiting for first review" }],
  ], { custom: true, pending: true }),
];

const ids = (c: string, ...t: string[]) => t.map((x) => `${c}.${x}`);

/** Connectors given to assistants, by assistant id. */
export const ASST_GRANTS: Record<string, Grant[]> = {
  hr: [{ c: "sf", tools: ids("sf", "leave", "payslip") }],
  sop: [{ c: "gis", tools: "all" }],
  wo: [{ c: "gis", tools: "all" }, { c: "oms", tools: ids("oms", "status", "crew") }],
  outage: [{ c: "gis", tools: "all" }, { c: "oms", tools: "all" }],
  bill: [{ c: "sapisu", tools: ids("sapisu", "account", "billing") }, { c: "billingdb", tools: ids("billingdb", "payments") }],
  complaint: [{ c: "sapisu", tools: ids("sapisu", "account") }, { c: "snow", tools: ids("snow", "create") }],
  cc: [{ c: "sapisu", tools: ids("sapisu", "account", "billing", "mcrstatus") }, { c: "billingdb", tools: ids("billingdb", "payments") }, { c: "mdm", tools: "all" }, { c: "oms", tools: ids("oms", "status") }],
  draft: [{ c: "eoffice", tools: ids("eoffice", "search", "note", "draft") }, { c: "outlook", tools: ids("outlook", "draft") }],
  minutes: [{ c: "outlook", tools: ids("outlook", "free", "draft") }],
  itsd: [{ c: "snow", tools: "all" }],
  tender: [{ c: "eoffice", tools: ids("eoffice", "search") }],
  reg: [{ c: "eoffice", tools: ids("eoffice", "search") }],
  rti: [{ c: "eoffice", tools: ids("eoffice", "search", "note", "draft") }],
  incident: [{ c: "gis", tools: "all" }],
  data: [{ c: "billingdb", tools: "all" }, { c: "pbi", tools: "all" }],
};

/** Connectors given to agents, by agent id. */
export const AGENT_GRANTS: Record<string, Grant[]> = {
  ag1: [{ c: "billingdb", tools: "all" }, { c: "sms", tools: ids("sms", "send") }],
  ag2: [{ c: "billingdb", tools: "all" }, { c: "ocr", tools: ids("ocr", "conf", "photo") }],
  ag3: [{ c: "billingdb", tools: "all" }, { c: "ocr", tools: "all" }, { c: "sapisu", tools: ids("sapisu", "mcr") }],
  ag4: [{ c: "billingdb", tools: "all" }, { c: "pbi", tools: "all" }],
  ag5: [{ c: "oracle", tools: ids("oracle", "vendor") }, { c: "outlook", tools: ids("outlook", "draft") }],
  ag6: [{ c: "snow", tools: "all" }],
  ag7: [{ c: "oracle", tools: ids("oracle", "vendor", "gl") }],
  ag8: [{ c: "sp", tools: "all" }],
  ag9: [{ c: "eoffice", tools: ids("eoffice", "search", "draft") }],
  ag10: [{ c: "oms", tools: ids("oms", "planned") }, { c: "sms", tools: ids("sms", "send") }],
  ag11: [{ c: "sf", tools: ids("sf", "leave") }, { c: "outlook", tools: ids("outlook", "draft") }],
  ag12: [{ c: "billingdb", tools: "all" }, { c: "sapisu", tools: ids("sapisu", "contact") }],
};

/** Connectors given to all staff (`all`), groups (`group:`) or people (`user:`) for their own chats. */
export let PEOPLE_GRANTS: PeopleGrant[] = [
  { to: "all", c: "snow", tools: ids("snow", "status", "kb", "create") },
  { to: "all", c: "sf", tools: ids("sf", "leave", "payslip", "apply") },
  { to: "all", c: "sp", tools: "all" },
  { to: "all", c: "outlook", tools: ids("outlook", "search", "free", "draft") },
  { to: "group:Commercial-CO", c: "billingdb", tools: "all" },
  { to: "group:Commercial-CO", c: "pbi", tools: "all" },
  { to: "group:Commercial-CO", c: "sapisu", tools: ids("sapisu", "account", "billing", "mcrstatus") },
  { to: "group:Finance-CO", c: "oracle", tools: "all" },
  { to: "group:Finance-CO", c: "pbi", tools: "all" },
  { to: "group:IT-Platform", c: "jira", tools: "all" },
  { to: "group:IT-Platform", c: "teams", tools: "all" },
  { to: "group:O&M-Field", c: "gis", tools: "all" },
  { to: "group:O&M-Field", c: "oms", tools: ids("oms", "status", "planned", "log") },
  { to: "group:CC-Agents", c: "oms", tools: ids("oms", "status", "planned") },
  { to: "user:u1", c: "ocr", tools: ids("ocr", "conf", "photo") },
  { to: "user:u1", c: "eoffice", tools: ids("eoffice", "search", "note", "draft") },
];

export const connById = (id: string | undefined): Conn | undefined => CONNS.find((c) => c.id === id);
export const toolById = (id: string): Tool | undefined => CONNS.flatMap((c) => c.tools).find((t) => t.id === id);
export const grantTools = (g: Grant): Tool[] => connById(g.c)?.tools.filter((t) => t.on && (g.tools === "all" || g.tools.includes(t.id))) ?? [];
export const asstGrants = (aid: string): Grant[] => (ASST_GRANTS[aid] ??= []);
export const agentGrants = (aid: string): Grant[] => (AGENT_GRANTS[aid] ??= []);
export const asstToolList = (aid: string): Tool[] => asstGrants(aid).flatMap(grantTools);

/** The grant list that holds a target's grants, or null for people (one shared list). */
function listOf(to: GrantTarget): Grant[] | null {
  if (to.startsWith("assistant:")) return asstGrants(to.slice(10));
  if (to.startsWith("agent:")) return agentGrants(to.slice(6));
  return null;
}
export const isPeople = (to: GrantTarget): boolean => to === "all" || to.startsWith("group:") || to.startsWith("user:");
export function getGrant(to: GrantTarget, c: string): Grant | undefined {
  const l = listOf(to);
  return l ? l.find((g) => g.c === c) : PEOPLE_GRANTS.find((g) => g.to === to && g.c === c);
}
/** Gives or changes a grant; true when it is new. */
export function setGrant(to: GrantTarget, c: string, tools: Grant["tools"]): boolean {
  const g = getGrant(to, c);
  if (g) {
    g.tools = tools;
    return false;
  }
  const l = listOf(to);
  if (l) l.push({ c, tools });
  else PEOPLE_GRANTS.push({ to, c, tools });
  return true;
}
export function delGrant(to: GrantTarget, c: string) {
  const l = listOf(to);
  if (l) {
    const i = l.findIndex((g) => g.c === c);
    if (i >= 0) l.splice(i, 1);
  } else PEOPLE_GRANTS = PEOPLE_GRANTS.filter((g) => !(g.to === to && g.c === c));
}
export function removeConnector(c: Conn) {
  for (const l of [...Object.values(ASST_GRANTS), ...Object.values(AGENT_GRANTS)]) {
    const i = l.findIndex((g) => g.c === c.id);
    if (i >= 0) l.splice(i, 1);
  }
  PEOPLE_GRANTS = PEOPLE_GRANTS.filter((g) => g.c !== c.id);
  CONNS.splice(CONNS.indexOf(c), 1);
}

export const connAsstIds = (cid: string): string[] => Object.keys(ASST_GRANTS).filter((k) => asstGrants(k).some((g) => g.c === cid));
export const connAgentIds = (cid: string): string[] => Object.keys(AGENT_GRANTS).filter((k) => agentGrants(k).some((g) => g.c === cid));
export const connPeopleGrants = (cid: string): PeopleGrant[] => PEOPLE_GRANTS.filter((g) => g.c === cid);

export const identLabel = (c: Conn): string => (c.ident === "user" ? "User-level account · each person’s own sign-in" : "Service-level account · limited to the person’s office and department");

export function targetLabel(to: GrantTarget): string {
  if (to === "all") return "All staff";
  if (to.startsWith("group:")) return to.slice(6);
  if (to.startsWith("user:")) return personName(to.slice(5));
  if (to.startsWith("assistant:")) return D.assistants.find((a) => a.id === to.slice(10))?.name ?? to;
  if (to.startsWith("agent:")) return (D.agentsA as AgentTuple[]).find((a) => a[0] === to.slice(6))?.[1] ?? to;
  return to;
}
export const targetPeople = (to: GrantTarget): number => (to === "all" ? 6940 : to.startsWith("group:") ? (D.groups.find((g) => g[0] === to.slice(6))?.[2] ?? 0) : to.startsWith("user:") ? 1 : 0);

/** id, name, department, owner id, level, … */
export type AgentTuple = [string, string, string, string, number, ...unknown[]];
export const agentById = (id: string): AgentTuple | undefined => (D.agentsA as AgentTuple[]).find((a) => a[0] === id);

/** What happens when the tool is called in an assistant or a person's chat. */
export function toolRule(t: Tool): string {
  if (!t.on) return t.fresh ? "New · off until IT reviews it" : "Off";
  if (t.kind === "read") return "Runs straight away";
  return t.confirm ? "The person confirms before it runs" : "Runs without asking (harmless)";
}

/** What happens when an agent calls the tool: writes ask the owner unless unattended and level 3 or 4. */
export function agentRule(ag: AgentTuple, t: Tool): string {
  if (!t.on) return "Off in IT settings";
  if (t.kind === "read") return "Runs";
  if (t.kind === "risky") return "Blocked for agents";
  return t.unattended && ag[4] >= 3 ? "Runs within its limit" : `Asks ${personName(ag[3]).split(" ")[0] ?? ""} first`;
}

/** Health from the installed or MCP list. */
export function connHealth(c: Conn): string {
  const r = (D.installed as [string, string, unknown, string][]).find((x) => x[0] === c.inst);
  if (r) return r[3];
  const m = (D.mcp as [string, string, number, string][]).find((x) => x[0] === c.inst);
  return m ? m[3] : "Healthy";
}

/** "3 assistants · All staff · 2 groups or people · 1 agent" */
export function connUse(c: Conn): string {
  const as = connAsstIds(c.id).length;
  const pg = connPeopleGrants(c.id);
  const ag = connAgentIds(c.id).length;
  const bits: string[] = [];
  if (as) bits.push(`${String(as)} assistant${as === 1 ? "" : "s"}`);
  if (pg.some((g) => g.to === "all")) bits.push("All staff");
  const gs = pg.filter((g) => g.to !== "all").length;
  if (gs) bits.push(`${String(gs)} ${gs === 1 ? "group or person" : "groups or people"}`);
  if (ag) bits.push(`${String(ag)} agent${ag === 1 ? "" : "s"}`);
  return bits.join(" · ") || "Not given yet";
}

/** Tools a discovery finds for a newly added system. */
export function discover(name: string, actions: boolean, notify: boolean): [string, string][] {
  const noun = name.replace(/\(.*?\)/g, "").trim();
  const l: [string, string][] = [[`Search ${noun}`, `Searches records in ${noun} the person can see.`], ["Get a record", "Reads one record by its number."]];
  if (actions) l.push(["Create a record", "Creates a record in the person’s name."], ["Update a record", "Updates fields on a record the person owns."], ["Delete a record", "Would delete a record."]);
  if (notify) l.push(["Send a notification", `Sends a notification through ${noun}.`]);
  return l;
}

/** Tools the nightly check would find next, for the demo. */
export const NEXT_FOUND: Record<string, [string, string, string]> = {
  sapisu: ["disc", "Disconnection order status", "Reads whether a disconnection order is open for a consumer."],
  snow: ["assign", "Assign a ticket", "Assigns a ticket to a support group."],
  billingdb: ["collections", "Daily collections", "Reads total collections by office and day."],
};
