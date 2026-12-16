// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Integrations endpoints. Layer: relay (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  ApprovalsSummary,
  AutomationRow,
  AutomationSummary,
  CatalogSummary,
  ChannelsRow,
  ChannelsSettings,
  ChannelsSummary,
  CustomRow,
  InstalledRow,
  InstalledSummary,
} from "../types/integrations";

export const getInstalledSummary = defineEndpoint<InstalledSummary>({
  id: "integrations.getInstalledSummary",
  method: "GET",
  path: "/admin/v1/integrations/installed/summary",
  layer: "relay",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Integrations › Installed.",
  response: "InstalledSummary",
  mock: "integrations/installed.summary.json",
  usedBy: ["/integrations/installed"],
});

export const listInstalled = defineEndpoint<ListResponse<InstalledRow>>({
  id: "integrations.listInstalled",
  method: "GET",
  path: "/admin/v1/integrations/installed",
  layer: "relay",
  kind: "list",
  summary: 'Rows of the "Installed" table on Integrations › Installed.',
  response: "ListResponse<InstalledRow>",
  mock: "integrations/installed.list.json",
  usedBy: ["/integrations/installed"],
});

export const getCatalogSummary = defineEndpoint<CatalogSummary>({
  id: "integrations.getCatalogSummary",
  method: "GET",
  path: "/admin/v1/integrations/catalog/summary",
  layer: "relay",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Integrations › Catalog (149).",
  response: "CatalogSummary",
  mock: "integrations/catalog.summary.json",
  usedBy: ["/integrations/catalog"],
});

export const getApprovalsSummary = defineEndpoint<ApprovalsSummary>({
  id: "integrations.getApprovalsSummary",
  method: "GET",
  path: "/admin/v1/integrations/approvals/summary",
  layer: "relay",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Integrations › Approval queue.",
  response: "ApprovalsSummary",
  mock: "integrations/approvals.summary.json",
  usedBy: ["/integrations/approvals"],
});

export const reject = defineEndpoint<ActionResult, ActionRequest>({
  id: "integrations.reject",
  method: "POST",
  path: "/admin/v1/integrations/approvals/actions/reject",
  layer: "relay",
  kind: "action",
  summary: '"Reject" on Integrations › Approval queue.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/integrations/approvals"],
});

export const approve = defineEndpoint<ActionResult, ActionRequest>({
  id: "integrations.approve",
  method: "POST",
  path: "/admin/v1/integrations/approvals/actions/approve",
  layer: "relay",
  kind: "action",
  summary: '"Approve" on Integrations › Approval queue.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/integrations/approvals"],
});

export const getChannelsSummary = defineEndpoint<ChannelsSummary>({
  id: "integrations.getChannelsSummary",
  method: "GET",
  path: "/admin/v1/integrations/channels/summary",
  layer: "relay",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Integrations › Channels.",
  response: "ChannelsSummary",
  mock: "integrations/channels.summary.json",
  usedBy: ["/integrations/channels"],
});

export const updateChannelsSettings = defineEndpoint<ChannelsSettings, Partial<ChannelsSettings>>({
  id: "integrations.updateChannelsSettings",
  method: "PATCH",
  path: "/admin/v1/integrations/channels/settings",
  layer: "relay",
  kind: "update",
  summary: "Change one or more settings on Integrations › Channels. Send only the fields that changed.",
  response: "ChannelsSettings",
  request: "Partial<ChannelsSettings>",
  mock: "integrations/channels.summary.json",
  usedBy: ["/integrations/channels"],
});

export const listChannels = defineEndpoint<ListResponse<ChannelsRow>>({
  id: "integrations.listChannels",
  method: "GET",
  path: "/admin/v1/integrations/channels",
  layer: "relay",
  kind: "list",
  summary: 'Rows of the "Channels" table on Integrations › Channels.',
  response: "ListResponse<ChannelsRow>",
  mock: "integrations/channels.list.json",
  usedBy: ["/integrations/channels"],
});

export const getAutomationSummary = defineEndpoint<AutomationSummary>({
  id: "integrations.getAutomationSummary",
  method: "GET",
  path: "/admin/v1/integrations/automation/summary",
  layer: "relay",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Integrations › Portal automation.",
  response: "AutomationSummary",
  mock: "integrations/automation.summary.json",
  usedBy: ["/integrations/automation"],
});

export const listAutomation = defineEndpoint<ListResponse<AutomationRow>>({
  id: "integrations.listAutomation",
  method: "GET",
  path: "/admin/v1/integrations/automation",
  layer: "relay",
  kind: "list",
  summary: 'Rows of the "Portal automation" table on Integrations › Portal automation.',
  response: "ListResponse<AutomationRow>",
  mock: "integrations/automation.list.json",
  usedBy: ["/integrations/automation"],
});

export const recordProcedure = defineEndpoint<ActionResult, ActionRequest>({
  id: "integrations.recordProcedure",
  method: "POST",
  path: "/admin/v1/integrations/automation/actions/record-procedure",
  layer: "relay",
  kind: "action",
  summary: '"Record a procedure" on Integrations › Portal automation.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/integrations/automation"],
});

export const listCustom = defineEndpoint<ListResponse<CustomRow>>({
  id: "integrations.listCustom",
  method: "GET",
  path: "/admin/v1/integrations/custom",
  layer: "relay",
  kind: "list",
  summary: 'Rows of the "Custom MCP servers" table on Integrations › Custom MCP servers.',
  response: "ListResponse<CustomRow>",
  mock: "integrations/custom.list.json",
  usedBy: ["/integrations/custom"],
});

export const registerMcpServer = defineEndpoint<ActionResult, ActionRequest>({
  id: "integrations.registerMcpServer",
  method: "POST",
  path: "/admin/v1/integrations/custom/actions/register-mcp-server",
  layer: "relay",
  kind: "action",
  summary: '"Register MCP server" on Integrations › Custom MCP servers.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/integrations/custom"],
});
