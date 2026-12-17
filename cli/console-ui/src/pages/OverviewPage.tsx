// Home: a map of the path a question takes through the 12 layers, the numbers that say whether
// the box is healthy, and the two lists an operator reads first.
import { useOverview } from "@/api/hooks";
import type { Overview } from "@/api/types";
import { Attention } from "@/features/overview/Attention";
import { LayerMap, LayerMapSkeleton } from "@/features/overview/LayerMap";
import { RunningNow } from "@/features/overview/RunningNow";
import { clock, gib, num } from "@/lib/format";
import { ErrorNote, PageHeader, Panel, Skeleton, Stat } from "@/ui";

const STAT_ROW = "grid grid-cols-5 rounded-lg border border-line bg-surface";
const STAT_CELL = "min-w-0 border-l border-line px-4 py-3 first:border-l-0";

function plural(count: number, one: string, many: string): string {
  return `${num(count)} ${count === 1 ? one : many}`;
}

function Stats({ overview }: { overview: Overview }) {
  const { host, git, layers, services } = overview;
  const built = layers.filter((layer) => layer.build === "built").length;
  const partial = layers.filter((layer) => layer.build === "partial").length;
  const stub = layers.filter((layer) => layer.build === "stub").length;

  const required = services.filter((service) => service.required);
  const answering = required.filter((service) => service.state === "up");
  const missing = required.filter((service) => service.state !== "up");

  const { available_gib: free, floor_gib: floor, total_gib: total } = host.memory;
  const low = free < floor;

  return (
    <div className={STAT_ROW}>
      <div className={STAT_CELL}>
        <Stat
          label="Layers built"
          value={
            <>
              {built}
              <span className="text-ink-3">/{layers.length}</span>
            </>
          }
          hint={
            partial + stub === 0
              ? "Every layer has its code"
              : `${partial} partly built, ${stub} not started`
          }
        />
      </div>
      <div className={STAT_CELL}>
        <Stat
          label="Required up"
          value={
            <>
              {answering.length}
              <span className={missing.length > 0 ? undefined : "text-ink-3"}>/{required.length}</span>
            </>
          }
          hint={
            required.length === 0
              ? "No service is marked required"
              : missing.length === 0
                ? "Every required service answers"
                : `Not up: ${missing.map((service) => service.name).join(", ")}`
          }
          {...(missing.length > 0 ? { tone: "down" as const } : {})}
        />
      </div>
      <div className={STAT_CELL}>
        <Stat
          label="Memory free"
          value={gib(free)}
          unit="GiB"
          hint={
            low
              ? `${gib(floor - free)} GiB under the ${gib(floor)} GiB floor`
              : `${gib(free - floor)} GiB above the ${gib(floor)} GiB floor, of ${gib(total)}`
          }
          {...(low ? { tone: "down" as const } : {})}
        />
      </div>
      <div className={STAT_CELL}>
        <Stat
          label="Commits ahead"
          value={num(git.ahead)}
          hint={
            <>
              <span className="mono">{git.branch}</span>
              {", "}
              {git.dirty === 0
                ? "working tree clean"
                : `${plural(git.dirty, "file", "files")} changed, not committed`}
            </>
          }
        />
      </div>
      <div className={STAT_CELL}>
        <Stat
          label="Time now"
          value={clock(host.now)}
          unit="IST"
          hint={
            <>
              {host.name} <span className="mono">{host.lan_ip}</span>
            </>
          }
        />
      </div>
    </div>
  );
}

function Loading() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading the overview">
      <div className={STAT_ROW}>
        {["layers", "services", "memory", "git", "time"].map((key) => (
          <div key={key} className={STAT_CELL}>
            <Skeleton className="h-3 w-24" />
            <Skeleton className="mt-2.5 h-7 w-16" />
            <Skeleton className="mt-2 h-3 w-32 max-w-full" />
          </div>
        ))}
      </div>
      <LayerMapSkeleton />
      <div className="grid grid-cols-[minmax(0,5fr)_minmax(0,7fr)] gap-4">
        {["Needs attention", "Running now"].map((title) => (
          <Panel key={title} title={title}>
            <div className="space-y-3">
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
              <Skeleton className="h-4 w-3/5" />
            </div>
          </Panel>
        ))}
      </div>
    </div>
  );
}

export default function OverviewPage() {
  const { data, error, isPending } = useOverview();
  return (
    <>
      <PageHeader
        title="Overview"
        subtitle="The path a question takes through the 12 layers, and what is running on it now."
      />
      {error !== null && (
        <div className="pb-4">
          <ErrorNote
            error={error}
            what={data ? "the latest state (showing the last answer)" : "the overview"}
          />
        </div>
      )}
      {data ? (
        <div className="space-y-4">
          <Stats overview={data} />
          <LayerMap layers={data.layers} />
          <div className="grid grid-cols-[minmax(0,5fr)_minmax(0,7fr)] items-start gap-4">
            <Attention overview={data} />
            <RunningNow services={data.services} />
          </div>
        </div>
      ) : (
        isPending && <Loading />
      )}
    </>
  );
}
