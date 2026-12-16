// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Models & GPUs endpoints (layer: cortex).
import type { Stat, Series } from "./common";

/** A row of the "Model register" table on Models & GPUs › Model register. */
export interface CatalogRow {
  id: string;
  tier: string;
  used: string;
  size: string;
  version: string;
  licence: string;
  checksum: string;
  approved: string;
  status: string;
}

/** Editable settings on Models & GPUs › Origin policy. */
export interface OriginSettings {
  onlyAllowModelsApproved: boolean;
  requireSignedPackageMalware: boolean;
  reTestAfterEvery: boolean;
}

/** Everything Models & GPUs › Origin policy shows apart from its tables. */
export interface OriginSummary {
  settings: OriginSettings;
}

/** A row of the "Publisher origins" table on Models & GPUs › Origin policy. */
export interface PublisherOriginsRow {
  id: string;
  origin: string;
  policy: string;
  modelsRegister: string;
}

/** Everything Models & GPUs › GPU serving shows apart from its tables. */
export interface ServingSummary {
  stats: Stat[];
}

/** A row of the "GPU serving" table on Models & GPUs › GPU serving. */
export interface ServingRow {
  id: string;
  pool: string;
  hardware: string;
  serving: string;
  gpuUse: string;
  gpuUsePct: number;
  memory: string;
  queue: string;
  profile: string;
  health: string;
}

/** Editable settings on Models & GPUs › Capacity planner. */
export interface CapacitySettings {
  activeUsersPeak1: number;
  shareUsingReason60: number;
  voiceUsers150: number;
}

/** Everything Models & GPUs › Capacity planner shows apart from its tables. */
export interface CapacitySummary {
  forecastPeakLoadSeries: Series;
  settings: CapacitySettings;
}

/** A row of the "Customisation" table on Models & GPUs › Customisation. */
export interface AdaptersRow {
  id: string;
  adapter: string;
  baseModel: string;
  trainingData: string;
  testResult: string;
  status: string;
  trained: string;
  ownerPerson: string;
}
