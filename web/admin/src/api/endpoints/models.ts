// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Models & GPUs endpoints. Layer: cortex (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AdaptersRow,
  CapacitySettings,
  CapacitySummary,
  CatalogRow,
  OriginSettings,
  OriginSummary,
  PublisherOriginsRow,
  ServingRow,
  ServingSummary,
} from "../types/models";

export const listCatalog = defineEndpoint<ListResponse<CatalogRow>>({
  id: "models.listCatalog",
  method: "GET",
  path: "/admin/v1/models/catalog",
  layer: "cortex",
  kind: "list",
  summary: 'Rows of the "Model register" table on Models & GPUs › Model register.',
  response: "ListResponse<CatalogRow>",
  mock: "models/catalog.list.json",
  usedBy: ["/models/catalog"],
});

export const exportRegister = defineEndpoint<ActionResult, ActionRequest>({
  id: "models.exportRegister",
  method: "POST",
  path: "/admin/v1/models/catalog/actions/export-register",
  layer: "cortex",
  kind: "action",
  summary: '"Export register" on Models & GPUs › Model register.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/models/catalog"],
});

export const addModelReview = defineEndpoint<ActionResult, ActionRequest>({
  id: "models.addModelReview",
  method: "POST",
  path: "/admin/v1/models/catalog/actions/add-model-review",
  layer: "cortex",
  kind: "action",
  summary: '"Add model for review" on Models & GPUs › Model register.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/models/catalog"],
});

export const getOriginSummary = defineEndpoint<OriginSummary>({
  id: "models.getOriginSummary",
  method: "GET",
  path: "/admin/v1/models/origin/summary",
  layer: "cortex",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Models & GPUs › Origin policy.",
  response: "OriginSummary",
  mock: "models/origin.summary.json",
  usedBy: ["/models/origin"],
});

export const updateOriginSettings = defineEndpoint<OriginSettings, Partial<OriginSettings>>({
  id: "models.updateOriginSettings",
  method: "PATCH",
  path: "/admin/v1/models/origin/settings",
  layer: "cortex",
  kind: "update",
  summary: "Change one or more settings on Models & GPUs › Origin policy. Send only the fields that changed.",
  response: "OriginSettings",
  request: "Partial<OriginSettings>",
  mock: "models/origin.summary.json",
  usedBy: ["/models/origin"],
});

export const listPublisherOrigins = defineEndpoint<ListResponse<PublisherOriginsRow>>({
  id: "models.listPublisherOrigins",
  method: "GET",
  path: "/admin/v1/models/origin/publisher-origins",
  layer: "cortex",
  kind: "list",
  summary: 'Rows of the "Publisher origins" table on Models & GPUs › Origin policy.',
  response: "ListResponse<PublisherOriginsRow>",
  mock: "models/origin.publisher-origins.json",
  usedBy: ["/models/origin"],
});

export const getServingSummary = defineEndpoint<ServingSummary>({
  id: "models.getServingSummary",
  method: "GET",
  path: "/admin/v1/models/serving/summary",
  layer: "forge",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Models & GPUs › GPU serving.",
  response: "ServingSummary",
  mock: "models/serving.summary.json",
  usedBy: ["/models/serving"],
});

export const listServing = defineEndpoint<ListResponse<ServingRow>>({
  id: "models.listServing",
  method: "GET",
  path: "/admin/v1/models/serving",
  layer: "forge",
  kind: "list",
  summary: 'Rows of the "GPU serving" table on Models & GPUs › GPU serving.',
  response: "ListResponse<ServingRow>",
  mock: "models/serving.list.json",
  usedBy: ["/models/serving"],
});

export const healthCheck = defineEndpoint<ActionResult, ActionRequest>({
  id: "models.healthCheck",
  method: "POST",
  path: "/admin/v1/models/serving/actions/health-check",
  layer: "forge",
  kind: "action",
  summary: '"Health check" on Models & GPUs › GPU serving.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/models/serving"],
});

export const getCapacitySummary = defineEndpoint<CapacitySummary>({
  id: "models.getCapacitySummary",
  method: "GET",
  path: "/admin/v1/models/capacity/summary",
  layer: "forge",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Models & GPUs › Capacity planner.",
  response: "CapacitySummary",
  mock: "models/capacity.summary.json",
  usedBy: ["/models/capacity"],
});

export const updateCapacitySettings = defineEndpoint<CapacitySettings, Partial<CapacitySettings>>({
  id: "models.updateCapacitySettings",
  method: "PATCH",
  path: "/admin/v1/models/capacity/settings",
  layer: "forge",
  kind: "update",
  summary: "Change one or more settings on Models & GPUs › Capacity planner. Send only the fields that changed.",
  response: "CapacitySettings",
  request: "Partial<CapacitySettings>",
  mock: "models/capacity.summary.json",
  usedBy: ["/models/capacity"],
});

export const sendInfrastructure = defineEndpoint<ActionResult, ActionRequest>({
  id: "models.sendInfrastructure",
  method: "POST",
  path: "/admin/v1/models/capacity/actions/send-infrastructure",
  layer: "forge",
  kind: "action",
  summary: '"Send to infrastructure" on Models & GPUs › Capacity planner.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/models/capacity"],
});

export const listAdapters = defineEndpoint<ListResponse<AdaptersRow>>({
  id: "models.listAdapters",
  method: "GET",
  path: "/admin/v1/models/adapters",
  layer: "forge",
  kind: "list",
  summary: 'Rows of the "Customisation" table on Models & GPUs › Customisation.',
  response: "ListResponse<AdaptersRow>",
  mock: "models/adapters.list.json",
  usedBy: ["/models/adapters"],
});

export const createTrainingJob = defineEndpoint<ActionResult, ActionRequest>({
  id: "models.createTrainingJob",
  method: "POST",
  path: "/admin/v1/models/adapters/actions/new-training-job",
  layer: "forge",
  kind: "action",
  summary: '"New training job" on Models & GPUs › Customisation.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/models/adapters"],
});
