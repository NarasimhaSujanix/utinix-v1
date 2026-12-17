// Logs: every log the machine keeps for its services on the left, the chosen one on the right.
import { ScrollText } from "lucide-react";
import { NavLink, useParams } from "react-router";
import { useLogs } from "@/api/hooks";
import { bytes } from "@/features/logs/lines";
import { LogViewer } from "@/features/logs/LogViewer";
import { useFillHeight } from "@/features/terminal/useFillHeight";
import { ago } from "@/lib/format";
import { cn, Empty, ErrorNote, PageHeader, Skeleton } from "@/ui";

export default function LogsPage() {
  const { name } = useParams();
  const logs = useLogs();
  const [body, height] = useFillHeight<HTMLDivElement>();
  const selected = name ?? logs.data?.[0]?.name;
  const info = logs.data?.find((log) => log.name === selected);

  return (
    <div className="flex flex-col">
      <PageHeader
        title="Logs"
        subtitle="The end of every log this machine keeps for its services. Pick one, filter it, or follow it live."
      />
      <div
        ref={body}
        style={{ height: height ?? "calc(100dvh - 12rem)" }}
        className="flex min-h-0 gap-4"
      >
        <nav
          aria-label="Logs"
          className="flex w-64 shrink-0 flex-col overflow-hidden rounded-lg border border-line bg-surface"
        >
          <header className="flex h-10 shrink-0 items-center gap-2 border-b border-line px-3">
            <h2 className="text-sm font-medium text-ink">All logs</h2>
            {logs.data && <span className="tnum text-xs text-ink-3">{logs.data.length}</span>}
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {logs.isPending ? (
              <div className="space-y-4 p-3" role="status" aria-label="Loading logs">
                {[0, 1, 2, 3, 4, 5].map((index) => (
                  <div key={index} className="space-y-1.5">
                    <Skeleton className="h-3.5 w-2/3" />
                    <Skeleton className="h-3 w-1/2" />
                  </div>
                ))}
              </div>
            ) : logs.isError && !logs.data ? (
              <div className="p-3">
                <ErrorNote error={logs.error} what="the list of logs" />
              </div>
            ) : logs.data.length === 0 ? (
              <Empty title="No logs yet">A log appears here once its service has started.</Empty>
            ) : (
              <ul className="p-1">
                {logs.data.map((log) => (
                  <li key={log.name}>
                    <NavLink
                      to={`/logs/${encodeURIComponent(log.name)}`}
                      className={({ isActive }) =>
                        cn(
                          "block rounded-md px-2.5 py-1.5 transition-colors",
                          isActive || log.name === selected ? "bg-hover" : "hover:bg-hover",
                        )
                      }
                    >
                      <span
                        className={cn(
                          "mono block truncate text-xs",
                          log.bytes === 0 ? "text-ink-3" : "text-ink",
                        )}
                      >
                        {log.name}
                      </span>
                      <span className="tnum flex gap-1.5 truncate text-2xs text-ink-3">
                        <span>{log.bytes === 0 ? "empty" : bytes(log.bytes)}</span>
                        {log.modified !== null && (
                          <>
                            <span aria-hidden>·</span>
                            <span>{ago(log.modified)}</span>
                          </>
                        )}
                      </span>
                    </NavLink>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </nav>

        <section
          aria-label={selected === undefined ? "Log" : `Log ${selected}`}
          className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-lg border border-line bg-surface"
        >
          {selected !== undefined ? (
            <LogViewer name={selected} info={info} listed={logs.data !== undefined} />
          ) : logs.isPending ? (
            <div className="space-y-2.5 p-3" aria-hidden>
              <Skeleton className="h-3.5 w-2/3" />
              <Skeleton className="h-3.5 w-1/2" />
              <Skeleton className="h-3.5 w-3/5" />
            </div>
          ) : (
            <div className="flex flex-1 items-center justify-center">
              <Empty icon={ScrollText} title="No log to show">
                {logs.isError
                  ? "The list of logs did not load, so there is nothing to pick from."
                  : "Nothing on this machine has written a log yet."}
              </Empty>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
