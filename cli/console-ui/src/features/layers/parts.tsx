// Small pieces every layer view shares, so a layer's state reads the same on the map, in the
// table and on its own page.
import { Box, type LucideIcon } from "lucide-react";
import type { BuildState, LayerId, LayerSummary, RunState } from "@/api/types";
import { num } from "@/lib/format";
import { BUILD_LABEL, LAYERS, RUN_LABEL, runTone } from "@/lib/layers";
import { Badge, cn, Owner, StatusDot, Tooltip } from "@/ui";

const ORDER = new Map<string, number>(LAYERS.map((layer, index) => [layer.id, index]));

/** Layers in the order a question travels through them. */
export function inPathOrder<T extends { id: LayerId }>(layers: readonly T[]): T[] {
  return [...layers].sort(
    (a, b) => (ORDER.get(a.id) ?? LAYERS.length) - (ORDER.get(b.id) ?? LAYERS.length),
  );
}

export function layerHref(id: LayerId): string {
  return `/layers/${id}`;
}

const META = new Map<string, { short: string; icon: LucideIcon }>(
  LAYERS.map((layer) => [layer.id, layer]),
);

/** The icon and short name for a layer id that came from the API. An id this page does not
 * know (a layer added on the server first) still gets a name and an icon instead of a crash. */
export function layerMeta(id: string): { short: string; icon: LucideIcon } {
  return META.get(id) ?? { short: id, icon: Box };
}

/** The dot and word for what a layer is doing right now. */
export function RunLabel({ run, className }: { run: RunState; className?: string }) {
  const tone = runTone(run);
  return (
    <span className={cn("inline-flex items-center gap-2 whitespace-nowrap", className)}>
      {/* The word says the state; the dot would only repeat it to a screen reader. */}
      <span aria-hidden className="inline-flex">
        <StatusDot tone={tone} />
      </span>
      <span
        className={
          tone === "down"
            ? "text-down"
            : tone === "warn"
              ? "text-warn"
              : tone === "off"
                ? "text-ink-3"
                : "text-ink"
        }
      >
        {RUN_LABEL[run]}
      </span>
    </span>
  );
}

/** How much of the layer exists. Built is an outline, the rest is quieter: no colour. */
export function BuildBadge({ build }: { build: BuildState }) {
  return (
    <Badge
      tone={build === "built" ? "neutral" : "ghost"}
      className={cn(build !== "built" && "border border-dashed border-line-strong")}
    >
      {BUILD_LABEL[build]}
    </Badge>
  );
}

/** The people who own a layer. `compact` shows initials only, with names on hover. */
export function Owners({ names, compact = false }: { names: readonly string[]; compact?: boolean }) {
  if (names.length === 0) return <span className="text-ink-4">No owner</span>;
  if (compact) {
    return (
      <Tooltip label={names.join(", ")}>
        <span className="inline-flex items-center gap-1">
          {names.map((name) => (
            <Owner key={name} name={name} compact />
          ))}
          <span className="sr-only">{names.join(", ")}</span>
        </span>
      </Tooltip>
    );
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
      {names.map((name) => (
        <Owner key={name} name={name} />
      ))}
    </span>
  );
}

/** The one number worth showing next to a layer's name. `short` is for a narrow tile. */
export function keyNumber(layer: LayerSummary, short = false): string {
  if (layer.required > 0) return `${layer.up}/${layer.required} ${short ? "up" : "services"}`;
  if (layer.code.files === 0) return short ? "no code" : "no code yet";
  return `${num(layer.code.files)} ${layer.code.files === 1 ? "file" : "files"}`;
}

/** "I-4", "I-5" as small badges; the full text on hover when it is known. */
export function InvariantBadges({
  ids,
  texts,
  max,
}: {
  ids: readonly string[];
  texts?: ReadonlyMap<string, string>;
  max?: number;
}) {
  if (ids.length === 0) return <span className="text-ink-4">—</span>;
  const shown = max === undefined ? ids : ids.slice(0, max);
  const hidden = ids.slice(shown.length);
  return (
    <span className="inline-flex items-center gap-1">
      {shown.map((id) => {
        const text = texts?.get(id);
        const badge = <Badge className="mono">{id}</Badge>;
        return text === undefined ? (
          <span key={id}>{badge}</span>
        ) : (
          <Tooltip key={id} label={text}>
            <span>{badge}</span>
          </Tooltip>
        );
      })}
      {hidden.length > 0 && (
        <Tooltip label={hidden.join(", ")}>
          <span>
            <Badge tone="ghost" className="tnum">
              +{hidden.length}
            </Badge>
          </span>
        </Tooltip>
      )}
    </span>
  );
}
