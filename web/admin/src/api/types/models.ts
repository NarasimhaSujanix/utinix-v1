// Request and response shapes for the Models & GPUs endpoints (layer: cortex).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
import type { BreakdownItem, Series, Stat } from "./common";

export interface ModelRow {
  id: string;
  tier: string;
  usedFor: string;
  size: string;
  version: string;
  licence: string;
  checksum: string;
  approved: string;
  status: string;
  servedOn: string;
  origin: string;
}

/** The register is view only: the platform team adds, approves and retires models through the change process. */
export interface ModelsView {
  stats: Stat[];
  items: ModelRow[];
}

export interface ModelDetail {
  model: ModelRow;
  /** Steps of a review still in progress; null once the model is approved. */
  review: { step: string; status: string }[] | null;
  /** The approval record of an approved model; null while in review. */
  record: { requestedBy: string; proofRun: string; approved: string } | null;
  routes: { route: string; role: "Primary" | "Fallback" }[];
  benchmarks: BreakdownItem[];
}

export interface OriginPolicy {
  approvedOnly: boolean;
  signedPackages: boolean;
  retestOnUpgrade: boolean;
  origins: { id: string; origin: string; policy: "Allow" | "Deny"; models: number }[];
}

export interface PoolRow {
  id: string;
  name: string;
  hardware: string;
  serving: string;
  gpuUse: number;
  memory: number;
  queue: number;
  tokensPerSecond: number;
  health: string;
  profile: string;
  note: string | null;
}

export interface ServingView {
  stats: Stat[];
  pools: PoolRow[];
}

export interface PoolDetail {
  pool: PoolRow;
  gpus: { id: string; use: number }[];
  /** Busiest GPU use per day, last 7 days. */
  busy: Series;
  note: string;
}

export interface CapacityPlan {
  profile: "S" | "M" | "L";
  gpus80: number;
  gpus48: number;
  have80: number;
  have48: number;
  enough: boolean;
  forecast: Series;
}

/** Where an adapter's training data can come from. */
export interface AdapterSource {
  id: "coll" | "chat" | "test" | "lens" | "file";
  icon: string;
  name: string;
  what: string;
  goodFor: string;
}

/** One adapter, with its full record from the gap a test found to where it is used. */
export interface AdapterRow {
  id: string;
  name: string;
  task: "Recognition" | "Format" | "Style";
  base: string;
  status: string;
  date: string;
  owner: string;
  gap: { assistant: string; finding: string };
  source: AdapterSource["id"];
  where: string;
  found: number;
  kept: number;
  masked: string;
  removed: string;
  split: { train: number; tune: number; heldBack: number };
  dataApproved: string;
  run: { where: string; started: string; took: string; when: string };
  results: { label: string; before: number; after: number }[];
  usedBy: { name: string; how: string }[];
  usedNext: string | null;
  rejectedWhy: string | null;
  approvers: string[];
  checksum: string | null;
}

export interface AdapterJobRow {
  id: string;
  name: string;
  base: string;
  source: AdapterSource["id"];
  data: string;
  status: string;
  progress: number;
  when: string;
  owner: string;
}

/** View only: the ML team prepares and runs training jobs. */
export interface AdaptersView {
  stats: Stat[];
  items: AdapterRow[];
  jobs: AdapterJobRow[];
  sources: AdapterSource[];
}
