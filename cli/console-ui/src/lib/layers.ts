// What the page knows about the 12 layers without asking the server: an icon, a short name and
// where each sits on the path a question travels. Facts (owner, state, code) come from the API.
import {
  Activity,
  Cable,
  Cpu,
  Database,
  KeyRound,
  Layers,
  MessagesSquare,
  ScanText,
  ShieldCheck,
  SlidersHorizontal,
  Waypoints,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import type { BuildState, LayerId, RunState, ServiceState } from "@/api/types";
import type { Tone } from "@/ui";

export interface LayerMeta {
  id: LayerId;
  short: string;
  icon: LucideIcon;
  /** Where it sits: the user's side, the answer path, or the platform under everything. */
  band: "entry" | "path" | "platform";
}

export const LAYERS: readonly LayerMeta[] = [
  { id: "converse-chat", short: "Converse chat", icon: MessagesSquare, band: "entry" },
  { id: "converse-admin", short: "Converse admin", icon: SlidersHorizontal, band: "entry" },
  { id: "keystone", short: "Keystone", icon: KeyRound, band: "path" },
  { id: "shield-proof", short: "Shield + Proof", icon: ShieldCheck, band: "path" },
  { id: "weave", short: "Weave", icon: Workflow, band: "path" },
  { id: "lens", short: "Lens", icon: ScanText, band: "path" },
  { id: "vault", short: "Vault", icon: Database, band: "path" },
  { id: "conduit", short: "Conduit", icon: Waypoints, band: "path" },
  { id: "cortex-forge", short: "Cortex + Forge", icon: Cpu, band: "path" },
  { id: "relay", short: "Relay", icon: Cable, band: "path" },
  { id: "pulse", short: "Pulse", icon: Activity, band: "platform" },
  { id: "bedrock", short: "Bedrock", icon: Layers, band: "platform" },
];

export const LAYER_BY_ID: Readonly<Record<LayerId, LayerMeta>> = Object.fromEntries(
  LAYERS.map((layer) => [layer.id, layer]),
) as Record<LayerId, LayerMeta>;

/** Who calls whom when a question is answered. `label` is what crosses the edge. */
export const EDGES: readonly { from: LayerId; to: LayerId; label: string }[] = [
  { from: "converse-chat", to: "keystone", label: "session cookie" },
  { from: "converse-admin", to: "keystone", label: "session cookie" },
  { from: "keystone", to: "shield-proof", label: "verified identity" },
  { from: "shield-proof", to: "weave", label: "masked text" },
  { from: "weave", to: "lens", label: "documents to read" },
  { from: "lens", to: "vault", label: "clauses and chunks" },
  { from: "weave", to: "vault", label: "retrieval, in SQL" },
  { from: "weave", to: "conduit", label: "model calls" },
  { from: "conduit", to: "cortex-forge", label: "limits applied" },
  { from: "weave", to: "relay", label: "approved actions" },
];

export function runTone(run: RunState): Tone {
  switch (run) {
    case "up":
      return "up";
    case "degraded":
      return "warn";
    case "down":
      return "down";
    case "library":
      return "idle";
    case "not_built":
      return "off";
  }
}

export const RUN_LABEL: Record<RunState, string> = {
  up: "Up",
  degraded: "Degraded",
  down: "Down",
  library: "In the API",
  not_built: "Not built",
};

export const BUILD_LABEL: Record<BuildState, string> = {
  built: "Built",
  partial: "Partly built",
  stub: "Not started",
};

export function serviceTone(state: ServiceState, required: boolean): Tone {
  switch (state) {
    case "up":
      return "up";
    case "paused":
    case "starting":
    case "stopping":
      return "warn";
    case "down":
      return required ? "down" : "idle";
  }
}

export const SERVICE_LABEL: Record<ServiceState, string> = {
  up: "Up",
  down: "Down",
  paused: "Paused",
  starting: "Starting",
  stopping: "Stopping",
};
