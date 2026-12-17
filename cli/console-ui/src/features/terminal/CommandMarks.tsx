import { Hourglass, Zap } from "lucide-react";
import type { CommandSpec } from "@/api/types";
import { Tooltip } from "@/ui";

/** Two quiet marks a command can carry: it changes something, and it takes a while. */
export function CommandMarks({ spec }: { spec: CommandSpec }) {
  if (!spec.mutating && !spec.slow) return null;
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 text-ink-3">
      {spec.mutating && (
        <Tooltip label="Changes what is running or stored. Asks before it runs.">
          <span className="inline-flex">
            <Zap className="size-3.5" strokeWidth={1.75} aria-hidden />
            <span className="sr-only">Changes what is running or stored.</span>
          </span>
        </Tooltip>
      )}
      {spec.slow && (
        <Tooltip label="Usually takes more than 10 seconds.">
          <span className="inline-flex">
            <Hourglass className="size-3.5" strokeWidth={1.75} aria-hidden />
            <span className="sr-only">Usually takes more than 10 seconds.</span>
          </span>
        </Tooltip>
      )}
    </span>
  );
}
