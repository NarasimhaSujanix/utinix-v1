// Integrations (prototype p2, p4 and catalog.js): installed connectors, the catalogue, the approval
// queue, channels, portal automation and custom MCP servers, answered from the shared demo model.
// The tool library handlers live in ./assistants.
import type { ActionResult, ListResponse } from "../../api/types/common";
import type {
  ApprovalDecision,
  ApprovalItem,
  AutomationView,
  CatalogView,
  ChannelUpdate,
  ChannelsSettings,
  ChannelsView,
  ConnectorAction,
  ConnectorDetail,
  ConnectorInstall,
  ConnectorKind,
  InstalledRow,
  McpReview,
  McpServerDetail,
  McpServerRow,
  ProcedureRecord,
} from "../../api/types/integrations";
import catalogJson from "../model/catalog.json";
import { CONNS } from "../model/connectors";
import { D, personName } from "../model/db";
import { Problem, bodyOf, slug, type Computed } from "./types";

/** name, category, kinds, health, sync, runs as, writes */
type InstalledTuple = [string, string, ConnectorKind[], string, string, string, string];
/** id, requester, assistant, action, system, preview, when */
type ApprovalTuple = [string, string, string, string, string, string, string];
/** portal, flow, ladder step, runs, success %, approver, status */
type FlowTuple = [string, string, number, number, number, string, string];
/** name, address, tools, health, review, available to */
type McpTuple = [string, string, number, string, string, string];

const CATALOG = catalogJson as unknown as Record<string, { n: number; d: string; items: [string, ConnectorKind[]][] }>;

const ok = (message: string): ActionResult => ({ ok: true, message });
const installed = () => D.installed as InstalledTuple[];
const approvals = () => D.approvals as ApprovalTuple[];
const mcp = () => D.mcp as McpTuple[];

const row = (c: InstalledTuple): InstalledRow => ({ id: slug(c[0]), name: c[0], category: c[1], kinds: c[2], health: c[3], sync: c[4], runsAs: c[5], writes: c[6] });
const findConnector = (id: string | undefined) => {
  const c = installed().find((x) => slug(x[0]) === id);
  if (!c) throw new Problem(404, "not_found", "No such connector.");
  return c;
};


const getConnector: Computed = (ctx): ConnectorDetail => {
  const c = findConnector(ctx.params.connectorId);
  const problem = c[3] === "Healthy" || c[3] === "Disabled" ? null : c[3] === "Token expired" ? "The service token expired at 09:12. Lookups return “not available” until it is renewed." : "Delivery is slower than usual: 3% of messages retried.";
  return {
    row: row(c),
    problem,
    details: [
      { label: "Runs as", value: c[5] },
      { label: "Kinds", value: c[2].join(", ") },
      { label: "Writes", value: c[6] === "Approval" ? "Prepared by the assistant, approved by a person" : "Read-only" },
      { label: "Credentials", value: "In your secrets vault · rotated Nov 30" },
      { label: "Calls (24 h)", value: (c[0].length * 413).toLocaleString("en-IN") },
    ],
    availableTo: D.groups.slice(0, 4).map((g) => g[0]),
  };
};

const connectorAction: Computed = (ctx): ActionResult => {
  const c = findConnector(ctx.params.connectorId);
  const { action } = bodyOf<ConnectorAction>(ctx);
  switch (action) {
    case "renew":
      if (c[3] !== "Token expired") throw new Problem(409, "not_expired", "The token has not expired.");
      c[3] = "Healthy";
      return ok("Token renewed from the secrets vault");
    case "disable":
      c[3] = "Disabled";
      return ok(`${c[0]} disabled · assistants that use it say it is not available`);
    case "enable":
      c[3] = "Healthy";
      return ok(`${c[0]} enabled`);
    default:
      if (c[3] === "Disabled") throw new Problem(409, "disabled", "Enable the connector before testing it.");
      return ok(c[3] === "Token expired" ? "Test call failed: token expired" : "Test call succeeded in 180 ms");
  }
};

const getCatalog: Computed = (ctx): CatalogView => {
  const q = (ctx.query.get("q") ?? "").toLowerCase();
  const only = ctx.query.get("category") ?? "All";
  const have = new Set(installed().map((c) => c[0]));
  const categories = Object.entries(CATALOG)
    .filter(([name]) => only === "All" || name === only)
    .map(([name, c]) => ({ name, count: c.n, description: c.d, items: c.items.filter((x) => !q || x[0].toLowerCase().includes(q)).map(([n, kinds]) => ({ name: n, kinds, installed: have.has(n) })) }))
    .filter((c) => c.items.length);
  return { total: Object.values(CATALOG).reduce((n, c) => n + c.items.length, 0), categories, shown: categories.reduce((n, c) => n + c.items.length, 0) };
};

const installConnector: Computed = (ctx): ActionResult => {
  const b = bodyOf<ConnectorInstall>(ctx);
  const item = CATALOG[b.category ?? ""]?.items.find((x) => x[0] === b.name);
  if (!item || !b.category) throw new Problem(404, "not_found", "That connector is not in the catalogue.");
  if (installed().some((x) => x[0] === item[0])) throw new Problem(409, "installed", "That connector is already installed.");
  let url: URL;
  try {
    url = new URL((b.address ?? "").trim());
  } catch {
    throw new Problem(422, "address", "Give the connection address inside your network, starting https://");
  }
  if (url.protocol !== "https:") throw new Problem(422, "https", "Connections must use https.");
  const asUser = (b.credentials ?? "").includes("each user");
  installed().push([item[0], b.category, item[1], "Healthy", "Live", asUser ? "As signed-in user" : "Service account (vault)", item[1].includes("Actions") ? "Approval" : "—"]);
  return ok(`${item[0]} added for ${b.availableTo === "Everyone" ? "everyone" : "admins"} · test before wider release`);
};

const listApprovals: Computed = (): ListResponse<ApprovalItem> => {
  const items = approvals().map((a) => ({ id: a[0], requestedBy: a[1], assistant: a[2], action: a[3], system: a[4], preview: a[5], when: a[6] }));
  return { items, total: items.length };
};

const decideApproval: Computed = (ctx): ActionResult => {
  const all = approvals();
  const i = all.findIndex((a) => a[0] === ctx.params.approvalId);
  const a = all[i];
  if (!a) throw new Problem(404, "not_found", "That action was already decided.");
  if (a[1] === personName(D.me.id)) throw new Problem(403, "own_request", "You asked for this action, so someone else must approve it.");
  const { decision } = bodyOf<ApprovalDecision>(ctx);
  if (decision !== "approve" && decision !== "reject") throw new Problem(422, "decision", "Approve or reject.");
  all.splice(i, 1);
  return ok(decision === "approve" ? `Approved · sent to ${a[4]}` : "Rejected · requester notified");
};

const CHANNELS: [string, string, string, number, string][] = [
  ["Web workspace", "Browser, office network", "All", 6940, "Live"],
  ["Mobile app", "Android and iOS, with voice", "Safety and SOP, HR Policy, IT desk", 2140, "Live"],
  ["Microsoft Teams", "Chat bot in Teams", "HR Policy, IT desk, Minutes", 3120, "Live"],
  ["Call-centre desktop", "Side panel in the CRM", "Call-Centre Assist, Bill Explainer", 188, "Pilot"],
  ["WhatsApp (staff)", "Registered staff numbers only", "Safety and SOP", 0, "In testing"],
  ["Ask by email", "Reply-to address in the IT zone", "IT desk", 0, "Not started"],
  ["IVR voice", "Phone line for field crews (Bhasha)", "Safety and SOP", 0, "Not started"],
];
const channelSettings: ChannelsSettings = { lowBandwidth: true };
const liveAssistants = () => D.assistants.filter((a) => a.status === "Live" || a.status === "Pilot").map((a) => a.name);

const getChannels: Computed = (): ChannelsView => ({
  items: CHANNELS.map((c) => ({ id: slug(c[0]), name: c[0], how: c[1], assistants: c[2], users: c[3], status: c[4] })),
  lowBandwidth: channelSettings.lowBandwidth,
  assistantChoices: liveAssistants(),
});

const updateChannel: Computed = (ctx): ActionResult => {
  const c = CHANNELS.find((x) => slug(x[0]) === ctx.params.channelId);
  if (!c) throw new Problem(404, "not_found", "No such channel.");
  const b = bodyOf<ChannelUpdate>(ctx);
  const chosen = b.assistants ?? [];
  if (!chosen.length) throw new Problem(422, "none", "Choose at least one assistant, or leave the channel off.");
  c[2] = chosen.length === liveAssistants().length ? "All" : chosen.join(", ");
  return ok(`${c[0]} updated · ${b.languages ?? "English"}`);
};

const LADDER = ["Written procedure", "Supervised runs", "Recorded procedure", "Named action", "Trained agent (last resort)"];

const getAutomation: Computed = (): AutomationView => ({
  ladder: LADDER,
  items: (D.flows as FlowTuple[]).map((f) => ({ id: slug(`${f[0]} ${f[1]}`), portal: f[0], flow: f[1], ladder: f[2], runs: f[3], success: f[4] || null, approver: personName(f[5]), status: f[6] })),
});

const recordProcedure: Computed = (ctx): ActionResult => {
  const b = bodyOf<ProcedureRecord>(ctx);
  if (!b.portal?.trim() || !b.flow?.trim() || !b.steps?.trim()) throw new Problem(422, "missing", "Name the portal and the flow, and write the steps.");
  (D.flows as FlowTuple[]).unshift([b.portal.trim(), b.flow.trim(), 1, 0, 0, D.me.id, "Not started"]);
  return ok("Procedure saved at step 1 · next, supervised runs");
};

const mcpRow = (m: McpTuple, i: number): McpServerRow => ({ id: `m${String(i)}`, name: m[0], address: m[1], tools: m[2], health: m[3], review: m[4], availableTo: m[5], connectorId: CONNS.find((c) => c.inst === m[0])?.id ?? null });
const findMcp = (id: string | undefined) => {
  const i = Number((id ?? "").replace(/^m/, ""));
  const m = mcp()[i];
  if (!m) throw new Problem(404, "not_found", "No such MCP server.");
  return { m, i };
};

const MCP_TOOLS: McpServerDetail["tools"] = [
  { name: "get_reading", kind: "Lookup", permission: "Always allowed" },
  { name: "get_confidence_stats", kind: "Lookup", permission: "Always allowed" },
  { name: "get_image", kind: "Lookup", permission: "Ask each time" },
  { name: "flag_reading", kind: "Actions", permission: "Approval required" },
];


const reviewMcpServer: Computed = (ctx): ActionResult => {
  const { m } = findMcp(ctx.params.serverId);
  const { decision } = bodyOf<McpReview>(ctx);
  if (decision === "rescan") return ok("Tools re-discovered: no changes");
  if (m[3] !== "Pending review") throw new Problem(409, "reviewed", "This server has already been reviewed.");
  if (decision === "approve") {
    m[3] = "Healthy";
    m[4] = `Reviewed today by ${personName(D.me.id)}`;
    m[5] = "Selected groups";
    return ok("Approved for selected groups");
  }
  m[3] = "Rejected";
  m[4] = "Sent back to vendor";
  return ok("Sent back to vendor");
};

export const integrationHandlers: Record<string, Computed> = {
  "integrations.getInstalledSystem": getConnector,
  "integrations.connectorAction": connectorAction,
  "integrations.getCatalog": getCatalog,
  "integrations.installConnector": installConnector,
  "integrations.listApprovals": listApprovals,
  "integrations.decideApproval": decideApproval,
  "integrations.getChannels": getChannels,
  "integrations.updateChannelsSettings": (ctx): ChannelsSettings => Object.assign(channelSettings, bodyOf<ChannelsSettings>(ctx)),
  "integrations.updateChannel": updateChannel,
  "integrations.getAutomation": getAutomation,
  "integrations.recordProcedure": recordProcedure,
  "integrations.listMcpServers": (): ListResponse<McpServerRow> => ({ items: mcp().map(mcpRow), total: mcp().length }),
  "integrations.getMcpServer": (ctx): McpServerDetail => {
    const { m, i } = findMcp(ctx.params.serverId);
    return { row: mcpRow(m, i), tools: MCP_TOOLS.slice(0, Math.min(4, m[2])) };
  },
  "integrations.reviewMcpServer": reviewMcpServer,
};
