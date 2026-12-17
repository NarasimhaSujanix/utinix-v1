// One log, read from the end: a tail of 300 or 1,000 lines that refreshes by itself, or a live
// stream when Follow is on. Filter, wrap and copy act on what is on screen.
import { Copy, ListFilter, Radio, SearchX, WrapText } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { toast } from "sonner";
import { useLogTail } from "@/api/hooks";
import type { LogInfo } from "@/api/types";
import { FilterInput, Segmented, Toggle } from "@/features/services/fields";
import { ago, num } from "@/lib/format";
import { Empty, ErrorNote, IconButton, Skeleton } from "@/ui";
import { bytes, prepare } from "./lines";
import { LogPane } from "./LogPane";
import { useFollow, type FollowTarget } from "./useFollow";

type Count = "300" | "1000";

const COUNTS: readonly { id: Count; label: string }[] = [
  { id: "300", label: "300" },
  { id: "1000", label: "1,000" },
];

const SKELETON_WIDTHS = ["w-2/3", "w-1/2", "w-3/4", "w-2/5", "w-3/5", "w-1/2", "w-2/3", "w-1/3"];

export function LogViewer({
  name,
  info,
  listed,
}: {
  name: string;
  /** The log's entry in the list, when it has one. */
  info: LogInfo | undefined;
  /** The list of logs has loaded, so a missing entry means the name is not a known log. */
  listed: boolean;
}) {
  const [count, setCount] = useState<Count>("300");
  const [wrap, setWrap] = useState(false);
  const [filter, setFilter] = useState("");
  const [onlyMatches, setOnlyMatches] = useState(true);
  const [follow, setFollow] = useState<FollowTarget | null>(null);
  const [stopped, setStopped] = useState<{ name: string; reason: string } | null>(null);

  // Following belongs to one log: opening another log leaves it behind.
  const target = follow?.name === name ? follow : null;
  const tail = useLogTail(target ? undefined : name, Number(count));
  const onStop = useCallback(
    (reason: string) => {
      setFollow(null);
      setStopped({ name, reason });
    },
    [name],
  );
  const followed = useFollow(target, onStop);

  const lines = target ? followed : tail.data?.lines;
  const view = useMemo(
    () => prepare(lines ?? [], filter, onlyMatches),
    [filter, lines, onlyMatches],
  );
  const filtering = filter.trim() !== "";

  async function copy() {
    try {
      await navigator.clipboard.writeText(view.rows.map((row) => row.text).join("\n"));
      toast(`Copied ${num(view.rows.length)} ${view.rows.length === 1 ? "line" : "lines"}`);
    } catch (error) {
      toast.error("Could not copy", {
        description: error instanceof Error ? error.message : String(error),
      });
    }
  }

  return (
    <>
      <header className="flex min-h-12 shrink-0 flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <div className="min-w-40 flex-1">
          <h2 className="mono truncate text-sm font-medium text-ink">{name}</h2>
          <p className="tnum truncate text-xs text-ink-3">
            {info
              ? [
                  info.service,
                  bytes(info.bytes),
                  info.modified === null ? null : `written ${ago(info.modified)}`,
                ]
                  .filter((part) => part !== null)
                  .join(" · ")
              : listed
                ? "Not in the list of logs"
                : "\u00a0"}
          </p>
        </div>
        <FilterInput
          value={filter}
          onChange={setFilter}
          label="Filter lines"
          className="w-52"
        />
        <Toggle pressed={onlyMatches} onChange={setOnlyMatches} icon={ListFilter}>
          Matches only
        </Toggle>
        <Segmented<Count> label="Lines in the tail" value={count} onChange={setCount} options={COUNTS} />
        <Toggle
          pressed={target !== null}
          icon={Radio}
          busy={target !== null}
          onChange={(on) => {
            setStopped(null);
            setFollow(on ? { name, base: tail.data?.lines ?? [] } : null);
          }}
        >
          Follow
        </Toggle>
        <Toggle pressed={wrap} onChange={setWrap} icon={WrapText}>
          Wrap
        </Toggle>
        <IconButton
          icon={Copy}
          label="Copy the lines shown"
          disabled={view.rows.length === 0}
          onClick={() => {
            void copy();
          }}
        />
      </header>

      {stopped?.name === name && target === null && (
        <div role="status" className="shrink-0 border-b border-line px-3 py-1.5 text-xs text-warn">
          Following stopped: {stopped.reason} The tail below still refreshes every 3 s.
        </div>
      )}

      {lines === undefined ? (
        tail.isError ? (
          <div className="p-3">
            <ErrorNote error={tail.error} what={`the log ${name}`} />
          </div>
        ) : (
          <div className="flex-1 space-y-2.5 p-3" role="status" aria-label="Loading the log">
            {SKELETON_WIDTHS.map((width, index) => (
              <Skeleton key={index} className={`h-3.5 ${width}`} />
            ))}
          </div>
        )
      ) : (
        <LogPane
          rows={view.rows}
          needle={filter}
          wrap={wrap}
          label={`Log ${name}`}
          empty={
            view.total === 0 ? (
              <Empty title="This log is empty">
                Nothing has been written to it yet
                {target ? ". New lines will appear here as they are written." : "."}
              </Empty>
            ) : (
              <Empty icon={SearchX} title="No line matches">
                None of the {num(view.total)} lines contains “{filter.trim()}”.
              </Empty>
            )
          }
        />
      )}

      <footer className="tnum flex h-8 shrink-0 items-center gap-2 border-t border-line px-3 text-xs text-ink-3">
        {lines !== undefined && (
          <span>
            {filtering
              ? `${num(view.matching)} of ${num(view.total)} lines match`
              : `${num(view.total)} ${view.total === 1 ? "line" : "lines"}`}
          </span>
        )}
        <span className="flex-1" />
        {tail.isError && lines !== undefined && !target && (
          <span className="text-down">Refresh failed: {tail.error.message}</span>
        )}
        <span>
          {target
            ? "Following live"
            : `Last ${COUNTS.find((option) => option.id === count)?.label ?? count} lines, refreshed every 3 s`}
        </span>
      </footer>
    </>
  );
}
