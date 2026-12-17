// A small uPlot wrapper: lines or bars in the console's greys. Colours are read from the CSS
// variables at draw time, so the chart follows the theme; it fills its container's width and
// redraws when that changes. No legend: the caller labels the series next to the chart.
import { useEffect, useRef } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { useTheme } from "@/lib/theme";
import { cn } from "./index";

export type ChartTone = "ink" | "ink-2" | "ink-3" | "ink-4";

export interface ChartSeries {
  label: string;
  values: readonly (number | null)[];
  tone?: ChartTone;
  /** Lines only: a faint fill under the line. */
  area?: boolean;
}

/** A horizontal reference line, e.g. the memory floor. */
export interface ChartMarker {
  value: number;
  label?: string;
  tone?: "ink-3" | "down" | "warn";
}

export interface ChartProps {
  /** What the chart shows, for screen readers. */
  label: string;
  kind?: "line" | "bar";
  /** Ascending. Unix seconds when `time` is set; otherwise any numbers (bars: 0, 1, 2…). */
  x: readonly number[];
  series: readonly ChartSeries[];
  time?: boolean;
  /** Bars: the name under each bar, by index. */
  xLabels?: readonly string[];
  height?: number;
  /** false draws a sparkline: no axes, no grid. */
  axes?: boolean;
  /** Fix either end of the y scale; null leaves that end to the data. */
  yRange?: readonly [number | null, number | null];
  markers?: readonly ChartMarker[];
  formatY?: (value: number) => string;
  /** The index under the pointer, or null when it leaves. */
  onHover?: (index: number | null) => void;
  className?: string;
}

const MARKER_VAR = { "ink-3": "--ink-3", down: "--signal-down", warn: "--signal-warn" } as const;

function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** "#rrggbb" with an alpha; anything else is returned as it is. */
function withAlpha(colour: string, alpha: number): string {
  const match = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(colour);
  if (!match) return colour;
  const [r, g, b] = [match[1], match[2], match[3]].map((part) => parseInt(part ?? "0", 16));
  return `rgb(${r ?? 0} ${g ?? 0} ${b ?? 0} / ${alpha})`;
}

function aligned(x: readonly number[], series: readonly ChartSeries[]): uPlot.AlignedData {
  return [Array.from(x), ...series.map((entry) => Array.from(entry.values))];
}

interface Live {
  formatY: ((value: number) => string) | undefined;
  onHover: ((index: number | null) => void) | undefined;
  xLabels: readonly string[] | undefined;
  x: readonly number[];
  series: readonly ChartSeries[];
}

export function Chart({
  label,
  kind = "line",
  x,
  series,
  time = false,
  xLabels,
  height = 160,
  axes = true,
  yRange,
  markers,
  formatY,
  onHover,
  className,
}: ChartProps) {
  const [theme] = useTheme();
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<uPlot | null>(null);
  const live = useRef<Live>({ formatY, onHover, xLabels, x, series });

  // The newest callbacks and data, for the chart's own callbacks to read without a rebuild.
  useEffect(() => {
    live.current = { formatY, onHover, xLabels, x, series };
  });

  // Everything that changes the chart's structure, as one string: the chart is rebuilt when it
  // changes and only fed new data otherwise.
  const shape = JSON.stringify([
    kind,
    time,
    axes,
    height,
    theme,
    series.map((entry) => [entry.label, entry.tone ?? "ink", entry.area ?? false]),
    markers ?? [],
    yRange ?? [],
    onHover !== undefined,
  ]);

  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const ink3 = token("--ink-3");
    const line = token("--line");
    const font = `11px ${getComputedStyle(document.body).fontFamily}`;
    const bars = kind === "bar" ? uPlot.paths.bars?.({ size: [0.6, 48], radius: 0.15 }) : undefined;
    const limits: readonly [number | null, number | null] = yRange ?? [null, null];
    const lines = markers ?? [];
    const hover = live.current.onHover !== undefined;

    const range: uPlot.Range.Function = (_self, dataMin, dataMax) => {
      // uPlot passes null for both when there is no data yet.
      const values = [dataMin, dataMax, ...lines.map((marker) => marker.value)].filter(
        (value): value is number => typeof value === "number" && Number.isFinite(value),
      );
      let low = limits[0] ?? (kind === "bar" ? 0 : Math.min(...values, Infinity));
      let high = limits[1] ?? Math.max(...values, -Infinity);
      if (!Number.isFinite(low)) low = 0;
      if (!Number.isFinite(high)) high = low + 1;
      if (limits[0] === null && kind === "line") low -= (high - low) * 0.1;
      if (limits[1] === null) high += (high - low) * 0.1;
      if (high <= low) high = low + 1;
      return [low, high];
    };

    const axis: uPlot.Axis = {
      stroke: ink3,
      font,
      ticks: { show: false },
      grid: { stroke: line, width: 1 },
      gap: 6,
    };

    const options: uPlot.Options = {
      width: Math.max(1, Math.floor(element.clientWidth)),
      height,
      padding: axes ? [8, 8, 0, 0] : [3, 0, 3, 0],
      legend: { show: false },
      cursor: {
        show: hover,
        x: hover,
        y: false,
        drag: { x: false, y: false, setScale: false },
        points: { size: 6, width: 1.5 },
      },
      ...(time ? { tzDate: (ts: number) => uPlot.tzDate(new Date(ts * 1000), "Asia/Kolkata") } : {}),
      scales: {
        x: kind === "bar" ? { time: false, range: (_self, min, max) => [min - 0.5, max + 0.5] } : { time },
        y: { range },
      },
      axes: [
        {
          ...axis,
          show: axes,
          size: 26,
          grid: { show: false },
          ...(kind === "bar"
            ? {
                splits: () => live.current.x.map((_value, index) => index),
                values: (_self: uPlot, splits: number[]) =>
                  splits.map((split) => live.current.xLabels?.[split] ?? String(split)),
              }
            : {}),
        },
        {
          ...axis,
          show: axes,
          size: 48,
          values: (_self: uPlot, splits: number[]) =>
            splits.map((split) => live.current.formatY?.(split) ?? String(split)),
        },
      ],
      series: [
        {},
        ...series.map((entry): uPlot.Series => {
          const colour = token(`--${entry.tone ?? "ink"}`);
          return {
            label: entry.label,
            stroke: colour,
            width: kind === "bar" ? 0 : 1.5,
            points: { show: false },
            spanGaps: false,
            ...(bars ? { paths: bars, fill: colour } : {}),
            ...(kind === "line" && entry.area === true ? { fill: withAlpha(colour, 0.08) } : {}),
          };
        }),
      ],
      hooks: {
        draw: [
          (self) => {
            if (lines.length === 0) return;
            const { ctx, bbox } = self;
            const ratio = uPlot.pxRatio;
            ctx.save();
            ctx.lineWidth = ratio;
            ctx.setLineDash([3 * ratio, 3 * ratio]);
            ctx.font = `${11 * ratio}px ${getComputedStyle(document.body).fontFamily}`;
            ctx.textBaseline = "bottom";
            ctx.textAlign = "right";
            for (const marker of lines) {
              const y = Math.round(self.valToPos(marker.value, "y", true));
              if (y < bbox.top || y > bbox.top + bbox.height) continue;
              const colour = token(MARKER_VAR[marker.tone ?? "ink-3"]);
              ctx.strokeStyle = colour;
              ctx.fillStyle = colour;
              ctx.beginPath();
              ctx.moveTo(bbox.left, y);
              ctx.lineTo(bbox.left + bbox.width, y);
              ctx.stroke();
              if (marker.label !== undefined) {
                ctx.fillText(marker.label, bbox.left + bbox.width - 2 * ratio, y - 2 * ratio);
              }
            }
            ctx.restore();
          },
        ],
        setCursor: [
          (self) => {
            live.current.onHover?.(self.cursor.idx ?? null);
          },
        ],
      },
    };

    const plot = new uPlot(options, aligned(live.current.x, live.current.series), element);
    chart.current = plot;
    // uPlot's stylesheet gives the crosshair a fixed colour; use the theme's line instead.
    const crosshair = plot.root.querySelector<HTMLElement>(".u-cursor-x");
    if (crosshair) crosshair.style.borderRight = `1px solid ${token("--line-strong")}`;

    const observer = new ResizeObserver((entries) => {
      const width = Math.floor(entries[0]?.contentRect.width ?? 0);
      if (width > 0 && width !== plot.width) plot.setSize({ width, height });
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
      plot.destroy();
      chart.current = null;
    };
    // `shape` stands for every structural input above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape]);

  useEffect(() => {
    chart.current?.setData(aligned(x, series));
  }, [x, series]);

  return (
    <div
      ref={host}
      role="img"
      aria-label={label}
      className={cn("w-full min-w-0 overflow-hidden", className)}
      style={{ height }}
    />
  );
}
