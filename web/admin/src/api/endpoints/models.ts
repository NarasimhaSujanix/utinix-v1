// Models & GPUs endpoints (layer: cortex). Modelled on the utinix-admin mockup; owned by hand.
// View only: models, GPUs and training jobs change through the change process, not the console.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult } from "../types/common";
import type { AdaptersView, CapacityPlan, ModelDetail, ModelsView, OriginPolicy, PoolDetail, ServingView } from "../types/models";

export const listModels = defineEndpoint<ModelsView>({
  id: "models.listModels",
  method: "GET",
  path: "/admin/v1/models",
  layer: "cortex",
  kind: "list",
  summary: "Every model with licence, version, checksum and approval record, and counts for the header.",
  response: "ModelsView",
  usedBy: ["/models/catalog"],
});

export const getModel = defineEndpoint<ModelDetail, undefined, { modelId: string }>({
  id: "models.getModel",
  method: "GET",
  path: "/admin/v1/models/{modelId}",
  layer: "cortex",
  kind: "get",
  summary: "One model: package, checksum, where it runs, its review steps or approval record, the routes that use it and its benchmarks.",
  response: "ModelDetail",
  pathParams: ["modelId"],
  usedBy: ["/models/catalog"],
});

export const exportModelRegister = defineEndpoint<ActionResult, ActionRequest>({
  id: "models.exportModelRegister",
  method: "POST",
  path: "/admin/v1/models/actions/export",
  layer: "cortex",
  kind: "action",
  summary: "Export the model register for audit.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/models/catalog"],
});

export const getOriginPolicy = defineEndpoint<OriginPolicy>({
  id: "models.getOriginPolicy",
  method: "GET",
  path: "/admin/v1/models/origin-policy",
  layer: "cortex",
  kind: "get",
  summary: "Which publisher origins may be registered, and the package rules.",
  response: "OriginPolicy",
  usedBy: ["/models/origin"],
});

export const getServing = defineEndpoint<ServingView>({
  id: "models.getServing",
  method: "GET",
  path: "/admin/v1/models/serving",
  layer: "cortex",
  kind: "get",
  summary: "GPU pools: hardware, models served, use, memory, queue, profile and health.",
  response: "ServingView",
  usedBy: ["/models/serving"],
});

export const getPool = defineEndpoint<PoolDetail, undefined, { poolId: string }>({
  id: "models.getPool",
  method: "GET",
  path: "/admin/v1/models/pools/{poolId}",
  layer: "cortex",
  kind: "get",
  summary: "One GPU pool, the use of each GPU and its busiest hours over the last 7 days.",
  response: "PoolDetail",
  pathParams: ["poolId"],
  usedBy: ["/models/serving"],
});

export const planCapacity = defineEndpoint<CapacityPlan>({
  id: "models.planCapacity",
  method: "GET",
  path: "/admin/v1/models/capacity",
  layer: "cortex",
  kind: "get",
  summary: "Recommended profile and GPUs for ?users=, ?reasonShare= and ?voice=, against what is serving now, and the forecast peak.",
  response: "CapacityPlan",
  usedBy: ["/models/capacity"],
});

export const listAdapters = defineEndpoint<AdaptersView>({
  id: "models.listAdapters",
  method: "GET",
  path: "/admin/v1/models/adapters",
  layer: "cortex",
  kind: "list",
  summary: "Adapters with where their training data came from, how it was cleaned, results on held-back examples and where each is used; training jobs; and the training data sources.",
  response: "AdaptersView",
  usedBy: ["/models/adapters"],
});
