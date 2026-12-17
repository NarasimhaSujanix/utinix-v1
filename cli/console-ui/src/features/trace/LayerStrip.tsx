// Where the time went: one stacked bar, a segment per layer, in steps of grey.
import { Link } from "react-router";
import { ms } from "@/lib/format";
import { cn } from "@/ui";
import type { LayerTime } from "./summary";

/** Largest layer darkest. Past four layers the last grey repeats; the gaps keep them apart. */
const SHADES = ["bg-ink", "bg-ink-2", "bg-ink-3", "bg-ink-4"] as const;

function shade(rank: number): string {
  return SHADES[Math.min(rank, SHADES.length - 1)] ?? "bg-ink-4";
}

export function LayerStrip({ times, running }: { times: readonly LayerTime[]; running: boolean }) {
  const total = times.reduce((sum, entry) => sum + entry.ms, 0);
  const summary = times.map((entry) => `${entry.layer.name} ${ms(entry.ms)}`).join(", ");
  return (
    <section
      aria-label="Time by layer"
      className="rounded-lg border border-line bg-surface px-4 py-3"
    >
      <div className="flex items-baseline gap-3 pb-2.5">
        <h2 className="eyebrow">Time by layer</h2>
        <span className="tnum text-xs text-ink-2">
          {ms(total)}
          {running && <span className="text-ink-3"> so far</span>}
        </span>
        <span className="ml-auto hidden text-xs text-ink-3 md:block">
          Each step's own time, without the steps inside it
          {times.some((entry) => entry.layer.id === "conduit") && "; Conduit's includes the model it calls"}
        </span>
      </div>
      <div
        role="img"
        aria-label={summary === "" ? "No step has finished yet" : summary}
        className="flex h-2 gap-0.5 overflow-hidden rounded-sm bg-line"
      >
        {times.map(
          (entry, rank) =>
            entry.ms > 0 &&
            total > 0 && (
              <div
                key={entry.key}
                className={cn("h-full min-w-0.5 transition-[flex-grow] duration-300", shade(rank))}
                style={{ flexGrow: entry.ms, flexBasis: 0 }}
              />
            ),
        )}
      </div>
      <ul className="flex flex-wrap gap-x-5 gap-y-1 pt-2.5">
        {times.map((entry, rank) => {
          const share = total > 0 ? Math.round((entry.ms / total) * 100) : 0;
          const name = (
            <>
              <entry.layer.icon className="size-4 shrink-0 text-ink-3" strokeWidth={1.75} aria-hidden />
              <span className="text-ink">{entry.layer.name}</span>
            </>
          );
          return (
            <li key={entry.key} className="flex items-center gap-1.5 text-xs">
              <span aria-hidden className={cn("size-2 shrink-0 rounded-sm", shade(rank))} />
              {entry.layer.id !== null ? (
                <Link
                  to={`/layers/${entry.layer.id}`}
                  className="flex items-center gap-1.5 hover:underline"
                >
                  {name}
                </Link>
              ) : (
                <span className="flex items-center gap-1.5">{name}</span>
              )}
              <span className="tnum text-ink-2">{ms(entry.ms)}</span>
              <span className="tnum text-ink-3">{share}%</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
