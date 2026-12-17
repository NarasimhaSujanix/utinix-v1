// Numbers derived from a trace's steps: time per layer, totals, and which layer a step is.
import { CircleDashed, type LucideIcon } from "lucide-react";
import type { LayerId } from "@/api/types";
import { LAYER_BY_ID } from "@/lib/layers";
import type { Step, Trace } from "./types";

/** The trace names code packages; the console's layers pair some of them up. */
const LAYER_OF: Readonly<Record<string, LayerId>> = {
  keystone: "keystone",
  shield: "shield-proof",
  proof: "shield-proof",
  weave: "weave",
  lens: "lens",
  vault: "vault",
  conduit: "conduit",
  cortex: "cortex-forge",
  forge: "cortex-forge",
  relay: "relay",
  pulse: "pulse",
  bedrock: "bedrock",
  converse: "converse-chat",
};

export interface TraceLayer {
  id: LayerId | null; // null: a layer name this page does not know
  name: string;
  icon: LucideIcon;
}

export function layerOf(name: string): TraceLayer {
  const id = LAYER_OF[name.toLowerCase()];
  if (id === undefined) return { id: null, name, icon: CircleDashed };
  const meta = LAYER_BY_ID[id];
  return { id, name: meta.short, icon: meta.icon };
}

export interface LayerTime {
  layer: TraceLayer;
  key: string;
  ms: number;
  steps: number;
}

/** Time each layer spent itself: a step's time less the steps inside it, so nothing is counted
 * twice and the parts add up to the whole. Largest first. */
export function layerTimes(steps: readonly Step[]): LayerTime[] {
  const inside = new Map<number, number>();
  for (const step of steps) {
    if (step.parent !== null && step.end) {
      inside.set(step.parent, (inside.get(step.parent) ?? 0) + step.end.ms);
    }
  }
  const byLayer = new Map<string, LayerTime>();
  for (const step of steps) {
    const layer = layerOf(step.layer);
    const key = layer.id ?? `other:${layer.name}`;
    const entry = byLayer.get(key) ?? { layer, key, ms: 0, steps: 0 };
    entry.steps += 1;
    if (step.end) entry.ms += Math.max(0, step.end.ms - (inside.get(step.id) ?? 0));
    byLayer.set(key, entry);
  }
  return [...byLayer.values()].sort((a, b) => b.ms - a.ms);
}

export interface Totals {
  steps: number;
  failed: number;
  modelCalls: number;
  serverMs: number; // the outermost steps, added up
  longestMs: number;
  tokensIn: number | null;
  tokensOut: number | null;
}

function field(text: string, name: string): number | null {
  const match = new RegExp(`(?:^|[\\s·])${name}=(\\d+)`).exec(text);
  return match?.[1] === undefined ? null : Number(match[1]);
}

/** Tokens come from the log row Conduit shows with each gateway call (`in=115 · out=13`); when
 * no row is shown, from the usage on the completed event if it carries any. */
export function totals(trace: Trace): Totals {
  let serverMs = 0;
  let longestMs = 0;
  let failed = 0;
  let modelCalls = 0;
  let tokensIn: number | null = null;
  let tokensOut: number | null = null;
  for (const step of trace.steps) {
    const layer = layerOf(step.layer).id;
    if (layer === "conduit" || layer === "cortex-forge") modelCalls += 1;
    if (!step.end) continue;
    if (step.parent === null) serverMs += step.end.ms;
    longestMs = Math.max(longestMs, step.end.ms);
    if (!step.end.ok) failed += 1;
    if (layer !== "conduit") continue;
    for (const item of step.end.items) {
      const read = field(item.value, "in");
      const written = field(item.value, "out");
      if (read !== null) tokensIn = (tokensIn ?? 0) + read;
      if (written !== null) tokensOut = (tokensOut ?? 0) + written;
    }
  }
  const usage = trace.answer.completed?.usage;
  if (tokensIn === null && usage?.input_tokens !== undefined && usage.input_tokens > 0) {
    tokensIn = usage.input_tokens;
  }
  if (tokensOut === null && usage?.output_tokens !== undefined && usage.output_tokens > 0) {
    tokensOut = usage.output_tokens;
  }
  return {
    steps: trace.steps.length,
    failed,
    modelCalls,
    serverMs,
    longestMs,
    tokensIn,
    tokensOut,
  };
}
