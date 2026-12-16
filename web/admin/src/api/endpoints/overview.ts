// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Overview endpoints. Layer: pulse (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { OverviewSummary } from "../types/overview";

export const getOverviewSummary = defineEndpoint<OverviewSummary>({
  id: "overview.getOverviewSummary",
  method: "GET",
  path: "/admin/v1/overview/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Overview › overview.",
  response: "OverviewSummary",
  mock: "overview/overview.summary.json",
  usedBy: ["/"],
});
