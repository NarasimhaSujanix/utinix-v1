// How a document's kind and an ADR's status are named, the same in the reader and on a layer.
import type { DocRef } from "@/api/types";
import { Badge } from "@/ui";

export const KIND_LABEL: Record<DocRef["kind"], string> = {
  readme: "README",
  adr: "Decision",
  runbook: "Runbook",
  playbook: "Playbook",
  contract: "Contract",
  guide: "Guide",
  plan: "Plan",
};

/** An ADR's status. Accepted is the plain outline; anything not in force is quieter. The badge
 * shows the first word ("Accepted", "Proposed"); a longer status line is the tooltip. */
export function StatusBadge({ status }: { status: string }) {
  const full = status.trim();
  const settled = /^accepted\b/i.test(full);
  const word = /^[A-Za-z-]+/.exec(full)?.[0] ?? full;
  return (
    <span title={full === word ? undefined : full} className="shrink-0">
      <Badge
        tone={settled ? "neutral" : "ghost"}
        className={settled ? "" : "border border-dashed border-line-strong"}
      >
        {word}
        {full !== word && <span aria-hidden> *</span>}
        {full !== word && <span className="sr-only">: {full}</span>}
      </Badge>
    </span>
  );
}
