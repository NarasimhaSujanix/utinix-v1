// Every command the console may run, by group: the reference beside the terminal. A click puts
// the command on the prompt; a double-click or the run button runs it.
import { Play, SearchX } from "lucide-react";
import { useMemo, useState } from "react";
import { useCommands } from "@/api/hooks";
import type { CommandSpec } from "@/api/types";
import { FilterInput } from "@/features/services/fields";
import { cn, Empty, ErrorNote, IconButton, Skeleton } from "@/ui";
import { byGroup, needsArgument, specText } from "./args";
import { CommandMarks } from "./CommandMarks";

const SKELETON_WIDTHS = ["w-3/4", "w-1/2", "w-2/3", "w-2/5", "w-3/5", "w-1/2", "w-3/4", "w-2/5"];

function matches(spec: CommandSpec, words: readonly string[]): boolean {
  const haystack = `${specText(spec)} ${spec.title} ${spec.group}`.toLowerCase();
  return words.every((word) => haystack.includes(word));
}

export function CommandReference({
  onFill,
  onRun,
  busy,
}: {
  onFill: (spec: CommandSpec) => void;
  onRun: (spec: CommandSpec) => void;
  /** A command is running in the terminal: the run buttons wait. */
  busy: boolean;
}) {
  const commands = useCommands();
  const [filter, setFilter] = useState("");
  const groups = useMemo(() => {
    const words = filter.toLowerCase().split(/\s+/).filter((word) => word !== "");
    return byGroup((commands.data ?? []).filter((spec) => matches(spec, words)));
  }, [commands.data, filter]);
  const total = commands.data?.length ?? 0;
  const shown = groups.reduce((sum, [, specs]) => sum + specs.length, 0);

  return (
    <aside
      aria-label="Commands"
      className="flex w-80 shrink-0 flex-col overflow-hidden rounded-lg border border-line bg-surface"
    >
      <header className="flex h-10 shrink-0 items-center gap-2 px-3">
        <h2 className="text-sm font-medium text-ink">Commands</h2>
        {commands.data && (
          <span className="tnum text-xs text-ink-3">
            {filter === "" ? total : `${shown} of ${total}`}
          </span>
        )}
      </header>
      <div className="shrink-0 border-b border-line px-2 pb-2">
        <FilterInput value={filter} onChange={setFilter} label="Filter commands" />
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {commands.isPending ? (
          <div className="space-y-2.5 p-3" role="status" aria-label="Loading commands">
            {SKELETON_WIDTHS.map((width, index) => (
              <Skeleton key={index} className={cn("h-4", width)} />
            ))}
          </div>
        ) : commands.isError ? (
          <div className="p-3">
            <ErrorNote error={commands.error} what="the command list" />
          </div>
        ) : total === 0 ? (
          <Empty title="No commands">The console API lists no command it may run.</Empty>
        ) : shown === 0 ? (
          <Empty icon={SearchX} title="No command matches">
            Nothing has “{filter}” in its words, title or group.
          </Empty>
        ) : (
          groups.map(([group, specs]) => (
            <section key={group} aria-label={group} className="pb-1">
              <h3 className="eyebrow sticky top-0 z-10 bg-surface px-3 pt-3 pb-1">{group}</h3>
              <ul>
                {specs.map((spec) => (
                  <li key={spec.id} className="group/row relative flex items-center">
                    <button
                      type="button"
                      onClick={() => {
                        onFill(spec);
                      }}
                      onDoubleClick={() => {
                        onRun(spec);
                      }}
                      className="min-w-0 flex-1 px-3 py-1.5 text-left transition-colors hover:bg-hover focus-visible:bg-hover"
                    >
                      <span className="flex items-center gap-2">
                        <span className="mono min-w-0 truncate text-xs text-ink">
                          {specText(spec)}
                          {spec.takes !== null && <span className="text-ink-3"> {spec.takes}</span>}
                        </span>
                        <CommandMarks spec={spec} />
                      </span>
                      <span className="block truncate pr-7 text-xs text-ink-3">{spec.title}</span>
                    </button>
                    <IconButton
                      icon={Play}
                      label={
                        needsArgument(spec)
                          ? `Put utinix ${specText(spec)} on the prompt: it takes ${spec.takes ?? "an argument"}`
                          : `Run utinix ${specText(spec)}`
                      }
                      disabled={busy && !needsArgument(spec)}
                      onClick={() => {
                        onRun(spec);
                      }}
                      className="absolute right-1.5 opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100"
                    />
                  </li>
                ))}
              </ul>
            </section>
          ))
        )}
      </div>

      <footer className="shrink-0 border-t border-line px-3 py-2 text-xs text-ink-3">
        Click to put a command on the prompt. Double-click to run it.
      </footer>
    </aside>
  );
}
