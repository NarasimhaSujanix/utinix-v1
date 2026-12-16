// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// AI gateway endpoints. Layer: conduit (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  BudgetsRow,
  BudgetsSummary,
  KeysRow,
  OverviewSummary,
  PoliciesSettings,
  PoliciesSummary,
  RequestsRow,
  RoutingRow,
  RoutingSettings,
  RoutingSummary,
} from "../types/gateway";

export const getOverviewSummary = defineEndpoint<OverviewSummary>({
  id: "gateway.getOverviewSummary",
  method: "GET",
  path: "/admin/v1/gateway/overview/summary",
  layer: "conduit",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on AI gateway › Overview.",
  response: "OverviewSummary",
  mock: "gateway/overview.summary.json",
  usedBy: ["/gateway/overview"],
});

export const exportReport = defineEndpoint<ActionResult, ActionRequest>({
  id: "gateway.exportReport",
  method: "POST",
  path: "/admin/v1/gateway/overview/actions/export-report",
  layer: "conduit",
  kind: "action",
  summary: '"Export report" on AI gateway › Overview.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/gateway/overview"],
});

export const getRoutingSummary = defineEndpoint<RoutingSummary>({
  id: "gateway.getRoutingSummary",
  method: "GET",
  path: "/admin/v1/gateway/routing/summary",
  layer: "conduit",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on AI gateway › Models & routing.",
  response: "RoutingSummary",
  mock: "gateway/routing.summary.json",
  usedBy: ["/gateway/routing"],
});

export const updateRoutingSettings = defineEndpoint<RoutingSettings, Partial<RoutingSettings>>({
  id: "gateway.updateRoutingSettings",
  method: "PATCH",
  path: "/admin/v1/gateway/routing/settings",
  layer: "conduit",
  kind: "update",
  summary: "Change one or more settings on AI gateway › Models & routing. Send only the fields that changed.",
  response: "RoutingSettings",
  request: "Partial<RoutingSettings>",
  mock: "gateway/routing.summary.json",
  usedBy: ["/gateway/routing"],
});

export const listRouting = defineEndpoint<ListResponse<RoutingRow>>({
  id: "gateway.listRouting",
  method: "GET",
  path: "/admin/v1/gateway/routing",
  layer: "conduit",
  kind: "list",
  summary: 'Rows of the "Models & routing" table on AI gateway › Models & routing.',
  response: "ListResponse<RoutingRow>",
  mock: "gateway/routing.list.json",
  usedBy: ["/gateway/routing"],
});

export const createRoute = defineEndpoint<ActionResult, ActionRequest>({
  id: "gateway.createRoute",
  method: "POST",
  path: "/admin/v1/gateway/routing/actions/new-route",
  layer: "conduit",
  kind: "action",
  summary: '"New route" on AI gateway › Models & routing.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/gateway/routing"],
});

export const editRouting = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "gateway.editRouting",
  method: "POST",
  path: "/admin/v1/gateway/routing/{id}/actions/edit",
  layer: "conduit",
  kind: "action",
  summary: '"Edit" on AI gateway › Models & routing (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/gateway/routing"],
});

export const getBudgetsSummary = defineEndpoint<BudgetsSummary>({
  id: "gateway.getBudgetsSummary",
  method: "GET",
  path: "/admin/v1/gateway/budgets/summary",
  layer: "conduit",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on AI gateway › Budgets.",
  response: "BudgetsSummary",
  mock: "gateway/budgets.summary.json",
  usedBy: ["/gateway/budgets"],
});

export const listBudgets = defineEndpoint<ListResponse<BudgetsRow>>({
  id: "gateway.listBudgets",
  method: "GET",
  path: "/admin/v1/gateway/budgets",
  layer: "conduit",
  kind: "list",
  summary: 'Rows of the "Budgets" table on AI gateway › Budgets.',
  response: "ListResponse<BudgetsRow>",
  mock: "gateway/budgets.list.json",
  usedBy: ["/gateway/budgets"],
});

export const updateBudget = defineEndpoint<BudgetsRow, Partial<BudgetsRow>, { id: string }>({
  id: "gateway.updateBudget",
  method: "PATCH",
  path: "/admin/v1/gateway/budgets/{id}",
  layer: "conduit",
  kind: "update",
  summary: 'Change a row of the "Budgets" table (the toggles and choices in its cells).',
  response: "BudgetsRow",
  request: "Partial<BudgetsRow>",
  pathParams: ["id"],
  mock: "gateway/budgets.list.json",
  usedBy: ["/gateway/budgets"],
});

export const addBudget = defineEndpoint<ActionResult, ActionRequest>({
  id: "gateway.addBudget",
  method: "POST",
  path: "/admin/v1/gateway/budgets/actions/add-budget",
  layer: "conduit",
  kind: "action",
  summary: '"Add budget" on AI gateway › Budgets.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/gateway/budgets"],
});

export const temporaryIncreaseBudget = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "gateway.temporaryIncreaseBudget",
  method: "POST",
  path: "/admin/v1/gateway/budgets/{id}/actions/temporary-increase",
  layer: "conduit",
  kind: "action",
  summary: '"Temporary increase" on AI gateway › Budgets (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/gateway/budgets"],
});

export const listKeys = defineEndpoint<ListResponse<KeysRow>>({
  id: "gateway.listKeys",
  method: "GET",
  path: "/admin/v1/gateway/keys",
  layer: "conduit",
  kind: "list",
  summary: 'Rows of the "Apps & keys" table on AI gateway › Apps & keys.',
  response: "ListResponse<KeysRow>",
  mock: "gateway/keys.list.json",
  usedBy: ["/gateway/keys"],
});

export const createKey = defineEndpoint<ActionResult, ActionRequest>({
  id: "gateway.createKey",
  method: "POST",
  path: "/admin/v1/gateway/keys/actions/create-key",
  layer: "conduit",
  kind: "action",
  summary: '"Create key" on AI gateway › Apps & keys.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/gateway/keys"],
});

export const listRequests = defineEndpoint<ListResponse<RequestsRow>>({
  id: "gateway.listRequests",
  method: "GET",
  path: "/admin/v1/gateway/requests",
  layer: "conduit",
  kind: "list",
  summary: 'Rows of the "Request log" table on AI gateway › Request log.',
  response: "ListResponse<RequestsRow>",
  mock: "gateway/requests.list.json",
  usedBy: ["/gateway/requests"],
});

export const exportAction = defineEndpoint<ActionResult, ActionRequest>({
  id: "gateway.exportAction",
  method: "POST",
  path: "/admin/v1/gateway/requests/actions/export",
  layer: "conduit",
  kind: "action",
  summary: '"Export" on AI gateway › Request log.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/gateway/requests"],
});

export const getPoliciesSummary = defineEndpoint<PoliciesSummary>({
  id: "gateway.getPoliciesSummary",
  method: "GET",
  path: "/admin/v1/gateway/policies/summary",
  layer: "conduit",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on AI gateway › Gateway policies.",
  response: "PoliciesSummary",
  mock: "gateway/policies.summary.json",
  usedBy: ["/gateway/policies"],
});

export const updatePoliciesSettings = defineEndpoint<PoliciesSettings, Partial<PoliciesSettings>>({
  id: "gateway.updatePoliciesSettings",
  method: "PATCH",
  path: "/admin/v1/gateway/policies/settings",
  layer: "conduit",
  kind: "update",
  summary: "Change one or more settings on AI gateway › Gateway policies. Send only the fields that changed.",
  response: "PoliciesSettings",
  request: "Partial<PoliciesSettings>",
  mock: "gateway/policies.summary.json",
  usedBy: ["/gateway/policies"],
});
