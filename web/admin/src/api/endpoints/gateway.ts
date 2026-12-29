// AI gateway endpoints (layer: conduit). Modelled on the utinix-admin mockup; owned by hand.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult, ListResponse } from "../types/common";
import type {
  ApiTry,
  ApiTryResult,
  BudgetCreate,
  BudgetIncrease,
  BudgetsView,
  BudgetUpdate,
  GatewayOverview,
  GatewayPolicies,
  KeyCreate,
  KeyDetail,
  KeySecret,
  KeysView,
  KeyUpdate,
  RequestDetail,
  RequestRow,
  RouteCreate,
  RoutesView,
  RouteUpdate,
  RoutingRules,
} from "../types/gateway";

export const getGatewayOverview = defineEndpoint<GatewayOverview>({
  id: "gateway.getGatewayOverview",
  method: "GET",
  path: "/admin/v1/gateway/overview",
  layer: "conduit",
  kind: "get",
  summary: "Requests, tokens, latency and errors today, requests by hour, model health, usage by department and what needs attention.",
  response: "GatewayOverview",
  usedBy: ["/gateway/overview"],
});

export const exportGatewayReport = defineEndpoint<ActionResult, ActionRequest>({
  id: "gateway.exportGatewayReport",
  method: "POST",
  path: "/admin/v1/gateway/actions/export-report",
  layer: "conduit",
  kind: "action",
  summary: "Export the gateway report.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/gateway/overview"],
});

export const listRoutes = defineEndpoint<RoutesView>({
  id: "gateway.listRoutes",
  method: "GET",
  path: "/admin/v1/gateway/routes",
  layer: "conduit",
  kind: "list",
  summary: "Routes apps ask for, the model and fallback behind each, canary share, and the routing rules.",
  response: "RoutesView",
  usedBy: ["/gateway/routing"],
});

export const createRoute = defineEndpoint<ActionResult, RouteCreate>({
  id: "gateway.createRoute",
  method: "POST",
  path: "/admin/v1/gateway/routes",
  layer: "conduit",
  kind: "action",
  summary: "Create a route with a primary model and a fallback.",
  response: "ActionResult",
  request: "RouteCreate",
  usedBy: ["/gateway/routing"],
});

export const updateRoute = defineEndpoint<ActionResult, RouteUpdate, { routeId: string }>({
  id: "gateway.updateRoute",
  method: "PATCH",
  path: "/admin/v1/gateway/routes/{routeId}",
  layer: "conduit",
  kind: "update",
  summary: "Change the model, fallback or canary share behind a route. Proof re-tests the route afterwards.",
  response: "ActionResult",
  request: "RouteUpdate",
  pathParams: ["routeId"],
  usedBy: ["/gateway/routing"],
});

export const updateRoutingRules = defineEndpoint<RoutingRules, Partial<RoutingRules>>({
  id: "gateway.updateRoutingRules",
  method: "PATCH",
  path: "/admin/v1/gateway/routing-rules",
  layer: "conduit",
  kind: "update",
  summary: "Turn a routing rule on or off: fallback on long queues, retries, long-context routing, caching.",
  response: "RoutingRules",
  request: "Partial<RoutingRules>",
  usedBy: ["/gateway/routing"],
});

export const listKeys = defineEndpoint<KeysView>({
  id: "gateway.listKeys",
  method: "GET",
  path: "/admin/v1/gateway/keys",
  layer: "conduit",
  kind: "list",
  summary: "Every app key: routes, rate limit, budget, last use and status, with the choices for a new key.",
  response: "KeysView",
  usedBy: ["/gateway/keys"],
});

export const getKey = defineEndpoint<KeyDetail, undefined, { keyId: string }>({
  id: "gateway.getKey",
  method: "GET",
  path: "/admin/v1/gateway/keys/{keyId}",
  layer: "conduit",
  kind: "get",
  summary: "One app key and its use in the last 24 hours.",
  response: "KeyDetail",
  pathParams: ["keyId"],
  usedBy: ["/gateway/keys"],
});

export const createKey = defineEndpoint<KeySecret, KeyCreate>({
  id: "gateway.createKey",
  method: "POST",
  path: "/admin/v1/gateway/keys",
  layer: "conduit",
  kind: "action",
  summary: "Create an app key. The full key is in this response only; the gateway stores a hash.",
  response: "KeySecret",
  request: "KeyCreate",
  usedBy: ["/gateway/keys"],
});

export const updateKey = defineEndpoint<ActionResult, KeyUpdate, { keyId: string }>({
  id: "gateway.updateKey",
  method: "PATCH",
  path: "/admin/v1/gateway/keys/{keyId}",
  layer: "conduit",
  kind: "update",
  summary: "Change a key's guardrail profile or expiry.",
  response: "ActionResult",
  request: "KeyUpdate",
  pathParams: ["keyId"],
  usedBy: ["/gateway/keys"],
});

export const rotateKey = defineEndpoint<KeySecret, ActionRequest, { keyId: string }>({
  id: "gateway.rotateKey",
  method: "POST",
  path: "/admin/v1/gateway/keys/{keyId}/actions/rotate",
  layer: "conduit",
  kind: "action",
  summary: "Issue a new secret for a key; the old one keeps working for 24 hours.",
  response: "KeySecret",
  request: "ActionRequest",
  pathParams: ["keyId"],
  usedBy: ["/gateway/keys"],
});

export const revokeKey = defineEndpoint<ActionResult, ActionRequest, { keyId: string }>({
  id: "gateway.revokeKey",
  method: "POST",
  path: "/admin/v1/gateway/keys/{keyId}/actions/revoke",
  layer: "conduit",
  kind: "action",
  summary: "Revoke a key. The app stops working at once.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["keyId"],
  usedBy: ["/gateway/keys"],
});

export const tryApi = defineEndpoint<ApiTryResult, ApiTry>({
  id: "gateway.tryApi",
  method: "POST",
  path: "/admin/v1/gateway/actions/try",
  layer: "conduit",
  kind: "action",
  summary: "Send the example request as an app and return the response, for the how-to-call box.",
  response: "ApiTryResult",
  request: "ApiTry",
  usedBy: ["/gateway/keys"],
});

export const listBudgets = defineEndpoint<BudgetsView>({
  id: "gateway.listBudgets",
  method: "GET",
  path: "/admin/v1/gateway/budgets",
  layer: "conduit",
  kind: "list",
  summary: "Department budgets, use so far this month, alert thresholds and hard limits.",
  response: "BudgetsView",
  usedBy: ["/gateway/budgets"],
});

export const createBudget = defineEndpoint<ActionResult, BudgetCreate>({
  id: "gateway.createBudget",
  method: "POST",
  path: "/admin/v1/gateway/budgets",
  layer: "conduit",
  kind: "action",
  summary: "Add a monthly budget for a department.",
  response: "ActionResult",
  request: "BudgetCreate",
  usedBy: ["/gateway/budgets"],
});

export const updateBudget = defineEndpoint<ActionResult, BudgetUpdate, { budgetId: string }>({
  id: "gateway.updateBudget",
  method: "PATCH",
  path: "/admin/v1/gateway/budgets/{budgetId}",
  layer: "conduit",
  kind: "update",
  summary: "Change a budget's amount, alert threshold or hard limit.",
  response: "ActionResult",
  request: "BudgetUpdate",
  pathParams: ["budgetId"],
  usedBy: ["/gateway/budgets"],
});

export const increaseBudget = defineEndpoint<ActionResult, BudgetIncrease, { budgetId: string }>({
  id: "gateway.increaseBudget",
  method: "POST",
  path: "/admin/v1/gateway/budgets/{budgetId}/actions/increase",
  layer: "conduit",
  kind: "action",
  summary: "Raise a budget for a short period without changing the monthly figure.",
  response: "ActionResult",
  request: "BudgetIncrease",
  pathParams: ["budgetId"],
  usedBy: ["/gateway/budgets"],
});

export const listGatewayRequests = defineEndpoint<ListResponse<RequestRow>>({
  id: "gateway.listGatewayRequests",
  method: "GET",
  path: "/admin/v1/gateway/requests",
  layer: "conduit",
  kind: "list",
  summary: "Every call through the gateway. Filter with ?q=. Prompts are stored masked.",
  response: "ListResponse<RequestRow>",
  usedBy: ["/gateway/requests"],
});

export const getGatewayRequest = defineEndpoint<RequestDetail, undefined, { requestId: string }>({
  id: "gateway.getGatewayRequest",
  method: "GET",
  path: "/admin/v1/gateway/requests/{requestId}",
  layer: "conduit",
  kind: "get",
  summary: "One call: tokens, latency, status, cost and the masked prompt.",
  response: "RequestDetail",
  pathParams: ["requestId"],
  usedBy: ["/gateway/requests"],
});

export const exportGatewayRequests = defineEndpoint<ActionResult, ActionRequest>({
  id: "gateway.exportGatewayRequests",
  method: "POST",
  path: "/admin/v1/gateway/requests/actions/export",
  layer: "conduit",
  kind: "action",
  summary: "Export the request log.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/gateway/requests"],
});

export const getGatewayPolicies = defineEndpoint<GatewayPolicies>({
  id: "gateway.getGatewayPolicies",
  method: "GET",
  path: "/admin/v1/gateway/policies",
  layer: "conduit",
  kind: "get",
  summary: "Limits and rules applied to every call, whichever app sends it.",
  response: "GatewayPolicies",
  usedBy: ["/gateway/policies"],
});

export const updateGatewayPolicies = defineEndpoint<GatewayPolicies, Partial<GatewayPolicies>>({
  id: "gateway.updateGatewayPolicies",
  method: "PATCH",
  path: "/admin/v1/gateway/policies",
  layer: "conduit",
  kind: "update",
  summary: "Change a gateway limit or rule. Sovereign mode is not here: it needs two security admins.",
  response: "GatewayPolicies",
  request: "Partial<GatewayPolicies>",
  usedBy: ["/gateway/policies"],
});

