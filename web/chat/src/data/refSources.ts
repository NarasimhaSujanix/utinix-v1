import type { Source } from "services/api/types";
import { hoursAgo } from "lib/time";

// Generated from the reference prototype's D.SRC (ids not already in data/sources.ts).
export const refSources: Source[] = [
  { id: "s13", title: "Supply Code 2025 · Cl. 6.11", kind: "knowledge-article", kindLabel: "PDF in Regulatory collection", via: "Tariff orders and supply code", excerpt: "“Where a bill has been raised on estimated consumption, the difference shall be adjusted in the first bill raised on an actual reading.”", accessOk: true, retrievedAt: hoursAgo(4) },
  { id: "s14", title: "HHD RFP 2026 · §5.3 Evaluation", kind: "knowledge-article", kindLabel: "Tender document", via: "Tender documents 2026", excerpt: "Quality-and-cost based selection: technical score weight 70%, financial score weight 30%; minimum technical score 70.", accessOk: true, retrievedAt: hoursAgo(4) },
  { id: "s15", title: "Safety Manual 2023 · §7.4 · p. 66", kind: "knowledge-article", kindLabel: "Document in Safety collection", via: "Safety manuals and SOPs", excerpt: "“HT line work shall be carried out by a crew of not less than two persons, one of whom shall be a competent supervisor.”", accessOk: true, retrievedAt: hoursAgo(4) },
];
