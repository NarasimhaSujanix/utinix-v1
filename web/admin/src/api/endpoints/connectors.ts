// Connector endpoints (layer: relay). Modelled on the utinix-admin mockup of 22 Dec 2026; owned by hand.
// Connect a system once, Utinix finds its tools, then give the connector to assistants, agents or
// people. Every call runs as the person asking (I-2); writes still need an approved ActionRequest (I-8).
// Every change here is recorded in the audit log.
import { defineEndpoint } from "../endpoint";
import type { ActionResult } from "../types/common";
import type {
  AgentConnectorsView,
  ConnectRequest,
  ConnectResult,
  ConnectorsView,
  ConnectorUpdate,
  ConnectorView,
  GiveOptions,
  GrantRemove,
  GrantSet,
  GrantsView,
  PersonConnectors,
  ToolsOn,
  ToolsView,
  ToolUpdate,
} from "../types/connectors";

export const listConnectors = defineEndpoint<ConnectorsView>({
  id: "connectors.listConnectors",
  method: "GET",
  path: "/admin/v1/connectors",
  layer: "relay",
  kind: "list",
  summary: "Connected systems with their tools on, the account they run as, who has them and health, plus systems that make no tools (sign-in, knowledge sources, log export).",
  response: "ConnectorsView",
  usedBy: ["/integrations/installed"],
});

export const connect = defineEndpoint<ConnectResult, ConnectRequest>({
  id: "connectors.connect",
  method: "POST",
  path: "/admin/v1/connectors",
  layer: "relay",
  kind: "action",
  summary: "Connect a system from the catalogue or a custom MCP server, and discover its tools. Read tools start on, writes ask the person first, risky tools and every tool of a custom server start off.",
  response: "ConnectResult",
  request: "ConnectRequest",
  usedBy: ["/integrations/catalog", "/integrations/custom"],
});

export const getConnector = defineEndpoint<ConnectorView, undefined, { connectorId: string }>({
  id: "connectors.getConnector",
  method: "GET",
  path: "/admin/v1/connectors/{connectorId}",
  layer: "relay",
  kind: "get",
  summary: "One connector: its tools and their rules, who has it (assistants, people, agents) and its account and new-tools settings.",
  response: "ConnectorView",
  pathParams: ["connectorId"],
  usedBy: ["/integrations/c/:id"],
});

export const updateConnector = defineEndpoint<ActionResult, ConnectorUpdate, { connectorId: string }>({
  id: "connectors.updateConnector",
  method: "PATCH",
  path: "/admin/v1/connectors/{connectorId}",
  layer: "relay",
  kind: "action",
  summary: "Change the account a connector runs as (each person's own sign-in, or a service account limited to their office and department) or what happens to tools found later. Custom servers always review new tools.",
  response: "ActionResult",
  request: "ConnectorUpdate",
  pathParams: ["connectorId"],
  usedBy: ["/integrations/c/:id"],
});

export const disconnect = defineEndpoint<ActionResult, undefined, { connectorId: string }>({
  id: "connectors.disconnect",
  method: "DELETE",
  path: "/admin/v1/connectors/{connectorId}",
  layer: "relay",
  kind: "action",
  summary: "Disconnect a system. Every assistant, person and agent loses its tools at once.",
  response: "ActionResult",
  pathParams: ["connectorId"],
  usedBy: ["/integrations/c/:id"],
});

export const discoverTools = defineEndpoint<ActionResult, Record<string, never>, { connectorId: string }>({
  id: "connectors.discoverTools",
  method: "POST",
  path: "/admin/v1/connectors/{connectorId}/actions/discover",
  layer: "relay",
  kind: "action",
  summary: "Check the system for new operations now instead of waiting for the nightly check. New tools follow the connector's new-tools rule.",
  response: "ActionResult",
  request: "Record<string, never>",
  pathParams: ["connectorId"],
  usedBy: ["/integrations/c/:id"],
});

export const setToolsOn = defineEndpoint<ActionResult, ToolsOn, { connectorId: string }>({
  id: "connectors.setToolsOn",
  method: "POST",
  path: "/admin/v1/connectors/{connectorId}/actions/set-tools",
  layer: "relay",
  kind: "action",
  summary: "Finish connecting: switch on the discovered tools that were ticked and leave the rest off.",
  response: "ActionResult",
  request: "ToolsOn",
  pathParams: ["connectorId"],
  usedBy: ["/integrations/catalog", "/integrations/custom"],
});

export const updateTool = defineEndpoint<ActionResult, ToolUpdate, { connectorId: string; toolId: string }>({
  id: "connectors.updateTool",
  method: "PATCH",
  path: "/admin/v1/connectors/{connectorId}/tools/{toolId}",
  layer: "relay",
  kind: "action",
  summary: "Switch a tool on or off everywhere at once, or change whether the person confirms first, whether level 3–4 agents may run it unattended, its daily limit and the fields always hidden. Risky tools always ask and never run unattended.",
  response: "ActionResult",
  request: "ToolUpdate",
  pathParams: ["connectorId", "toolId"],
  usedBy: ["/integrations/c/:id", "/integrations/tools", "/agents/tools"],
});

export const listTools = defineEndpoint<ToolsView>({
  id: "connectors.listTools",
  method: "GET",
  path: "/admin/v1/connector-tools",
  layer: "relay",
  kind: "list",
  summary: "Every tool from every connector, filtered by ?kind= (Read, Write, Risky, New), ?connector= and ?q=.",
  response: "ToolsView",
  query: ["kind", "connector", "q"],
  usedBy: ["/integrations/tools"],
});

export const listGrants = defineEndpoint<GrantsView>({
  id: "connectors.listGrants",
  method: "GET",
  path: "/admin/v1/connector-grants",
  layer: "relay",
  kind: "list",
  summary: "Connectors given to one ?to= target: an assistant or agent, or a group or person for their own chats.",
  response: "GrantsView",
  query: ["to"],
  usedBy: ["/assistant/:id/tools", "/agent/:id", "/access/groups"],
});

export const setGrant = defineEndpoint<ActionResult, GrantSet>({
  id: "connectors.setGrant",
  method: "PUT",
  path: "/admin/v1/connector-grants",
  layer: "relay",
  kind: "action",
  summary: "Give a connector to an assistant, an agent, all staff, a group or a person, with all tools or selected tools. Replaces an existing grant.",
  response: "ActionResult",
  request: "GrantSet",
  usedBy: ["/integrations/c/:id", "/assistant/:id/tools", "/agent/:id", "/access/groups", "/user/:id/access"],
});

export const removeGrant = defineEndpoint<ActionResult, GrantRemove>({
  id: "connectors.removeGrant",
  method: "POST",
  path: "/admin/v1/connector-grants/actions/remove",
  layer: "relay",
  kind: "action",
  summary: "Take a connector away from a target at once.",
  response: "ActionResult",
  request: "GrantRemove",
  usedBy: ["/integrations/c/:id", "/assistant/:id/tools", "/agent/:id", "/access/groups", "/user/:id/access"],
});

export const getGiveOptions = defineEndpoint<GiveOptions>({
  id: "connectors.getGiveOptions",
  method: "GET",
  path: "/admin/v1/connector-grants/options",
  layer: "relay",
  kind: "get",
  summary: "Choices for the Give a connector dialog: connectors, assistants, groups and people, and the tools of ?connectorId= with what ?to= already has and any warning.",
  response: "GiveOptions",
  query: ["connectorId", "to"],
  usedBy: ["/integrations/c/:id", "/assistant/:id/tools", "/agent/:id", "/access/groups", "/user/:id/access"],
});

export const getAgentConnectors = defineEndpoint<AgentConnectorsView>({
  id: "connectors.getAgentConnectors",
  method: "GET",
  path: "/admin/v1/agent-connectors",
  layer: "relay",
  kind: "get",
  summary: "Connectors each agent has, and the writes agents may run unattended with their daily limits.",
  response: "AgentConnectorsView",
  usedBy: ["/agents/tools"],
});

export const getPersonConnectors = defineEndpoint<PersonConnectors, undefined, { userId: string }>({
  id: "connectors.getPersonConnectors",
  method: "GET",
  path: "/admin/v1/users/{userId}/connectors",
  layer: "relay",
  kind: "get",
  summary: "Connectors a person has in their own chats and why, inside the assistants they use, and given to them directly.",
  response: "PersonConnectors",
  pathParams: ["userId"],
  usedBy: ["/user/:id/access"],
});
