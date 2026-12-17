// The home screen's map: the 12 layers as tiles, joined by the edges a question crosses.
// Tiles are links placed over an SVG of the connectors; the platform band sits under the map
// because it serves every layer rather than one hop.
import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { Link } from "react-router";
import type { LayerId, LayerSummary } from "@/api/types";
import { InvariantBadges, keyNumber, layerHref, Owners, RunLabel } from "@/features/layers/parts";
import { EDGES, LAYERS, type LayerMeta } from "@/lib/layers";
import { cn, Owner, Panel, Skeleton, StatusDot } from "@/ui";
import { CELLS, geometry, layoutEdges, MAP_HEIGHT } from "./geometry";

/** Width of an element's content box, kept current as the page is resized. 0 until measured. */
function useMeasuredWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const element = ref.current;
    if (element === null) return;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry) setWidth(Math.floor(entry.contentRect.width));
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);
  return [ref, width] as const;
}

/** What crosses each edge of a layer, in words, for people who do not see the map. */
function describeEdges(id: LayerId, nameOf: (id: LayerId) => string): string {
  const incoming = EDGES.filter((edge) => edge.to === id).map(
    (edge) => `Receives ${edge.label} from ${nameOf(edge.from)}.`,
  );
  const outgoing = EDGES.filter((edge) => edge.from === id).map(
    (edge) => `Sends ${edge.label} to ${nameOf(edge.to)}.`,
  );
  return [...incoming, ...outgoing].join(" ");
}

type Emphasis = "rest" | "active" | "linked" | "faded";

function tileClass(layer: LayerSummary | undefined, emphasis: Emphasis): string {
  const quiet = layer === undefined || layer.run === "not_built";
  // Each property is set by exactly one class, so the result never depends on stylesheet order.
  return cn(
    "rounded-lg border transition-[border-color,background-color] duration-150",
    "[&>*]:transition-opacity [&>*]:duration-150",
    quiet && "border-dashed",
    emphasis === "active" ? "bg-raised" : quiet ? "bg-bg" : "bg-surface",
    emphasis === "active"
      ? "border-ink-3"
      : emphasis === "linked"
        ? "border-line-strong"
        : quiet
          ? "border-line-strong hover:border-ink-4"
          : "border-line hover:border-line-strong",
    // Fade what is written on the tile, not the tile: its surface must keep hiding the grid.
    emphasis === "faded" && "[&>*]:opacity-45",
  );
}

function MapTile({
  meta,
  layer,
  emphasis,
  roomy,
  style,
  description,
  onActive,
}: {
  meta: LayerMeta;
  layer: LayerSummary | undefined;
  emphasis: Emphasis;
  /** Wide enough to spell out a single owner's name. */
  roomy: boolean;
  style: CSSProperties;
  description: string;
  onActive: (active: boolean) => void;
}) {
  const quiet = layer === undefined || layer.run === "not_built";
  const describedBy = `map-edges-${meta.id}`;
  const soleOwner = layer?.owners.length === 1 ? layer.owners[0] : undefined;
  return (
    <>
      <Link
        to={layerHref(meta.id)}
        style={style}
        aria-describedby={describedBy}
        onMouseEnter={() => {
          onActive(true);
        }}
        onMouseLeave={() => {
          onActive(false);
        }}
        onFocus={() => {
          onActive(true);
        }}
        onBlur={() => {
          onActive(false);
        }}
        className={cn(
          "absolute flex flex-col justify-between p-2.5 text-left",
          tileClass(layer, emphasis),
        )}
      >
        <span className="flex items-center justify-between gap-2">
          <meta.icon
            className={cn("size-4 shrink-0", quiet ? "text-ink-3" : "text-ink-2")}
            strokeWidth={1.75}
            aria-hidden
          />
          {layer ? (
            <RunLabel run={layer.run} className="text-2xs" />
          ) : (
            <span className="text-2xs text-ink-4">No data</span>
          )}
        </span>
        <span className={cn("truncate text-sm font-medium", quiet ? "text-ink-3" : "text-ink")}>
          {layer?.name ?? meta.short}
        </span>
        <span className="flex items-center justify-between gap-2 text-2xs text-ink-3">
          {layer === undefined ? (
            <span>—</span>
          ) : soleOwner !== undefined && roomy ? (
            <span className="min-w-0 truncate">
              <Owner name={soleOwner} />
            </span>
          ) : (
            <Owners names={layer.owners} compact />
          )}
          {layer !== undefined && (
            <span className="tnum shrink-0">{keyNumber(layer, !roomy)}</span>
          )}
        </span>
      </Link>
      <span id={describedBy} className="sr-only">
        {description}
      </span>
    </>
  );
}

/** Pulse and Bedrock: one row each, under everything. */
function PlatformTile({ meta, layer }: { meta: LayerMeta; layer: LayerSummary | undefined }) {
  const quiet = layer === undefined || layer.run === "not_built";
  return (
    <Link
      to={layerHref(meta.id)}
      className={cn("flex h-14 min-w-0 items-center gap-3 px-3", tileClass(layer, "rest"))}
    >
      <meta.icon
        className={cn("size-4 shrink-0", quiet ? "text-ink-3" : "text-ink-2")}
        strokeWidth={1.75}
        aria-hidden
      />
      <span className="min-w-0 flex-1">
        <span className={cn("block truncate text-sm font-medium", quiet ? "text-ink-3" : "text-ink")}>
          {layer?.name ?? meta.short}
        </span>
        <span className="block truncate text-2xs text-ink-3">
          {layer ? layer.purpose : "No data from the console API"}
        </span>
      </span>
      {layer && (
        <>
          <span className="hidden xl:inline-flex">
            <InvariantBadges ids={layer.invariants} max={2} />
          </span>
          <Owners names={layer.owners} compact />
          <span className="tnum shrink-0 text-2xs text-ink-3">{keyNumber(layer)}</span>
          <RunLabel run={layer.run} className="text-2xs" />
        </>
      )}
    </Link>
  );
}

function Legend() {
  const items = [
    { tone: "up", label: "Up" },
    { tone: "idle", label: "Runs in the API" },
    { tone: "off", label: "Not built" },
  ] as const;
  return (
    <ul aria-label="Legend" className="flex items-center gap-4 text-2xs text-ink-3">
      {items.map((item) => (
        <li key={item.tone} className="flex items-center gap-1.5 whitespace-nowrap">
          <span aria-hidden className="inline-flex">
            <StatusDot tone={item.tone} />
          </span>
          {item.label}
        </li>
      ))}
    </ul>
  );
}

export function LayerMap({ layers }: { layers: readonly LayerSummary[] }) {
  const [ref, width] = useMeasuredWidth();
  const [active, setActive] = useState<LayerId | null>(null);

  const byId = new Map(layers.map((layer) => [layer.id, layer]));
  const nameOf = (id: LayerId) =>
    byId.get(id)?.name ?? LAYERS.find((layer) => layer.id === id)?.short ?? id;

  const g = geometry(width);
  const edges = width > 0 ? layoutEdges(EDGES, g) : [];
  const touches = (edge: { from: LayerId; to: LayerId }) =>
    active !== null && (edge.from === active || edge.to === active);
  const linked = new Set<LayerId>(
    EDGES.filter(touches).flatMap((edge) => [edge.from, edge.to]),
  );
  // The active layer's edges are drawn last, so they lie over the others where two share a run.
  const drawn = [...edges].sort((a, b) => Number(touches(a)) - Number(touches(b)));

  const onGrid = LAYERS.filter((meta) => CELLS[meta.id] !== undefined);
  const platform = LAYERS.filter((meta) => meta.band === "platform");
  const entryColumn = g.left(0);
  const pathColumn = g.left(1);

  return (
    <Panel
      flush
      title="The path of a question"
      hint="Hover or focus a layer to see what crosses each of its edges. Select it to open its page."
      actions={<Legend />}
    >
      <div
        ref={ref}
        className="dot-grid relative overflow-hidden bg-bg"
        style={{ height: MAP_HEIGHT }}
      >
        {width > 0 && (
          <>
            <div className="eyebrow absolute top-3.5" style={{ left: entryColumn }}>
              Entry
            </div>
            <div className="eyebrow absolute top-3.5" style={{ left: pathColumn }}>
              Answer path
            </div>
            <svg
              aria-hidden
              width={g.width}
              height={g.height}
              className="pointer-events-none absolute inset-0"
            >
              {drawn.map((edge) => {
                const on = touches(edge);
                const dim = active !== null && !on;
                return (
                  <g key={edge.key}>
                    <path
                      d={edge.line}
                      fill="none"
                      strokeWidth={1}
                      className={cn(
                        "transition-[stroke] duration-150",
                        on ? "stroke-ink" : dim ? "stroke-line-strong" : "stroke-ink-4",
                      )}
                    />
                    <path
                      d={edge.head}
                      className={cn(
                        "transition-[fill] duration-150",
                        on ? "fill-ink" : dim ? "fill-line-strong" : "fill-ink-4",
                      )}
                    />
                  </g>
                );
              })}
            </svg>
            {onGrid.map((meta) => {
              const cell = CELLS[meta.id];
              if (cell === undefined) return null;
              const emphasis: Emphasis =
                active === null
                  ? "rest"
                  : active === meta.id
                    ? "active"
                    : linked.has(meta.id)
                      ? "linked"
                      : "faded";
              return (
                <MapTile
                  key={meta.id}
                  meta={meta}
                  layer={byId.get(meta.id)}
                  emphasis={emphasis}
                  roomy={g.nodeW >= 168}
                  description={describeEdges(meta.id, nameOf)}
                  style={{
                    left: g.left(cell.col),
                    top: g.top(cell.row),
                    width: g.nodeW,
                    height: g.nodeH,
                  }}
                  onActive={(on) => {
                    setActive((current) => (on ? meta.id : current === meta.id ? null : current));
                  }}
                />
              );
            })}
            {edges.filter(touches).map((edge) => (
              <span
                key={edge.key}
                aria-hidden
                style={{ left: edge.labelAt.x, top: edge.labelAt.y }}
                className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-1/2 animate-in rounded-sm border border-line-strong bg-raised px-1.5 text-2xs whitespace-nowrap text-ink"
              >
                {edge.label}
              </span>
            ))}
          </>
        )}
      </div>
      <div className="border-t border-line px-6 py-3">
        <div className="flex items-baseline gap-2 pb-2">
          <span className="eyebrow">Platform</span>
          <span className="text-xs text-ink-3">Serves every layer, so it has no single edge.</span>
        </div>
        <div className="grid grid-cols-2 gap-3">
          {platform.map((meta) => (
            <PlatformTile key={meta.id} meta={meta} layer={byId.get(meta.id)} />
          ))}
        </div>
      </div>
    </Panel>
  );
}

export function LayerMapSkeleton() {
  return (
    <Panel flush title="The path of a question">
      <div className="p-4" style={{ height: MAP_HEIGHT + 104 }}>
        <Skeleton className="size-full" />
      </div>
    </Panel>
  );
}
