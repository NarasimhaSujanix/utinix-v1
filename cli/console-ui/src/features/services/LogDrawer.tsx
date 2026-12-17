// A service's log, from the row it belongs to: the last 300 lines in a drawer on the right,
// refreshed every 3 s and kept at the newest line. The Logs page has the full tools.
import { ArrowUpRight, X } from "lucide-react";
import { Dialog } from "radix-ui";
import { useMemo } from "react";
import { Link } from "react-router";
import { useLogTail } from "@/api/hooks";
import type { Service } from "@/api/types";
import { prepare } from "@/features/logs/lines";
import { LogPane } from "@/features/logs/LogPane";
import { num } from "@/lib/format";
import { Empty, ErrorNote, IconButton, Skeleton } from "@/ui";

const LINES = 300;
const SKELETON_WIDTHS = ["w-2/3", "w-1/2", "w-3/4", "w-2/5", "w-3/5", "w-1/2"];

function Tail({ name }: { name: string }) {
  const tail = useLogTail(name, LINES);
  const view = useMemo(() => prepare(tail.data?.lines ?? [], "", false), [tail.data]);
  if (!tail.data) {
    return tail.isError ? (
      <div className="flex-1 p-4">
        <ErrorNote error={tail.error} what={`the log ${name}`} />
      </div>
    ) : (
      <div className="flex-1 space-y-2.5 p-4" role="status" aria-label="Loading the log">
        {SKELETON_WIDTHS.map((width, index) => (
          <Skeleton key={index} className={`h-3.5 ${width}`} />
        ))}
      </div>
    );
  }
  return (
    <>
      <LogPane
        rows={view.rows}
        label={`Log ${name}`}
        empty={<Empty title="This log is empty">Nothing has been written to it yet.</Empty>}
      />
      <footer className="tnum flex h-8 shrink-0 items-center gap-2 border-t border-line px-4 text-xs text-ink-3">
        <span>
          {num(view.total)} {view.total === 1 ? "line" : "lines"}
        </span>
        <span className="flex-1" />
        {tail.isError ? (
          <span className="text-down">Refresh failed: {tail.error.message}</span>
        ) : (
          <span>Last {LINES} lines, refreshed every 3 s</span>
        )}
      </footer>
    </>
  );
}

export function LogDrawer({
  service,
  onClose,
}: {
  /** The service whose log is open, or null when the drawer is closed. */
  service: Service | null;
  onClose: () => void;
}) {
  const name = service?.log ?? null;
  return (
    <Dialog.Root
      open={service !== null && name !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[2px]" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 right-0 z-50 flex w-[min(46rem,100vw)] animate-in flex-col border-l border-line bg-surface shadow-pop"
        >
          <header className="flex h-12 shrink-0 items-center gap-2 border-b border-line pr-2 pl-4">
            <div className="min-w-0 flex-1">
              <Dialog.Title className="truncate text-sm font-medium text-ink">
                {service?.name} log
              </Dialog.Title>
              <p className="mono truncate text-xs text-ink-3">{name}</p>
            </div>
            {name !== null && (
              <Link
                to={`/logs/${encodeURIComponent(name)}`}
                className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium text-ink-2 transition-colors hover:bg-hover hover:text-ink"
              >
                Open in Logs
                <ArrowUpRight className="size-3.5" strokeWidth={1.75} aria-hidden />
              </Link>
            )}
            <Dialog.Close asChild>
              <IconButton icon={X} label="Close" />
            </Dialog.Close>
          </header>
          {name !== null && <Tail name={name} />}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
