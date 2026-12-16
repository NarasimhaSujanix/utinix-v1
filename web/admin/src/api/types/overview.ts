// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Overview endpoints (layer: pulse).
import type { Stat, Series, BreakdownItem, ListItem, PipelineStep, Notice } from "./common";

/** Everything Overview › overview shows apart from its tables. */
export interface OverviewSummary {
  stats: Stat[];
  pipeline: PipelineStep[];
  everyRequestTodayItems: ListItem[];
  questionsPerDaySeries: Series;
  budgetsMonth: BreakdownItem[];
  gpuPools: BreakdownItem[];
  notice: Notice;
}
