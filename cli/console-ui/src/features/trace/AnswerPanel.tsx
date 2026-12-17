// The answer as the SSE events build it: outcome, text, verified quotes and the totals.
import { Check } from "lucide-react";
import type { ReactNode } from "react";
import { ms, num } from "@/lib/format";
import { Badge, cn, Mono, Panel, Skeleton } from "@/ui";
import type { Totals } from "./summary";
import type { RefusalType, Trace } from "./types";
import { useNow } from "./useNow";

const REFUSAL: Record<RefusalType, { label: string; why: string }> = {
  not_found: {
    label: "not found",
    why: "No document this user may see answers it with a quote that can be verified, so Weave does not guess.",
  },
  out_of_scope: {
    label: "out of scope",
    why: "Not a work question Utinix answers.",
  },
  not_permitted: {
    label: "not permitted",
    why: "This user is not allowed the answer. The refusal says nothing about what the documents hold.",
  },
};

const STOPPED = {
  user: "Stopped by the user.",
  timeout: "Stopped: the answer took too long.",
  kill_switch: "Stopped by the kill switch.",
} as const;

function Outcome({ trace }: { trace: Trace }) {
  const { completed, stopped } = trace.answer;
  if (completed?.outcome === "answered") return <Badge tone="solid">Answered</Badge>;
  if (completed?.outcome === "partial") return <Badge tone="warn">Partial</Badge>;
  if (completed?.outcome === "refused") {
    return (
      <span className="flex items-center gap-2">
        <Badge>Refused</Badge>
        {completed.refusal_type !== undefined && (
          <span className="text-xs text-ink-2">{REFUSAL[completed.refusal_type].label}</span>
        )}
      </span>
    );
  }
  if (stopped !== null) return <Badge tone="warn">Stopped</Badge>;
  if (trace.status === "running") return <Badge tone="ghost">Working</Badge>;
  if (trace.status === "cancelled") return <Badge>Cancelled</Badge>;
  return <Badge tone="down">Failed</Badge>;
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="eyebrow">{label}</dt>
      <dd className="tnum pt-0.5 text-base font-medium text-ink">{children}</dd>
    </div>
  );
}

function Body({ trace }: { trace: Trace }) {
  const { answer } = trace;
  const refusal = answer.completed?.outcome === "refused" ? answer.completed.refusal_type : undefined;
  if (answer.completed?.outcome === "refused") {
    return (
      <div className="space-y-2">
        {answer.text !== "" && (
          <p className="text-base break-words whitespace-pre-wrap text-ink">{answer.text}</p>
        )}
        <p className="text-sm text-ink-2">
          {refusal !== undefined ? REFUSAL[refusal].why : "Weave refused without a refusal type."}
        </p>
      </div>
    );
  }
  if (answer.text !== "") {
    return (
      <p aria-live="polite" className="text-base break-words whitespace-pre-wrap text-ink">
        {answer.text}
      </p>
    );
  }
  if (trace.status === "running") {
    return (
      <div className="space-y-2" role="status" aria-label="Waiting for the answer">
        <Skeleton className="h-3.5 w-full" />
        <Skeleton className="h-3.5 w-4/5" />
        <p className="pt-1 text-xs text-ink-3">
          The text arrives only after every quote has been checked against its source.
        </p>
      </div>
    );
  }
  if (trace.status === "cancelled") {
    return <p className="text-sm text-ink-2">Cancelled before an answer arrived.</p>;
  }
  return <p className="text-sm text-ink-2">No answer arrived.</p>;
}

export function AnswerPanel({ trace, totals }: { trace: Trace; totals: Totals }) {
  const { answer } = trace;
  const running = trace.status === "running";
  const now = useNow(running, 100);
  const wall = trace.wallMs ?? (running ? Math.max(0, now - trace.startedAt) : null);
  return (
    <Panel
      title="Answer"
      hint={answer.alias !== null ? `Written by the '${answer.alias}' alias` : undefined}
      actions={<Outcome trace={trace} />}
      className="lg:sticky lg:top-6 lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto"
    >
      <div className="space-y-4">
        <Body trace={trace} />

        {answer.stopped !== null && <p className="text-sm text-warn">{STOPPED[answer.stopped]}</p>}
        {trace.error !== null && (
          <p role="alert" className="rounded-md border border-down/40 px-3 py-2 text-sm break-words text-down">
            {trace.error}
          </p>
        )}
        {answer.thinking !== "" && (
          <div>
            <div className="eyebrow pb-1">Thinking, summarised</div>
            <p className="text-xs break-words whitespace-pre-wrap text-ink-2">{answer.thinking}</p>
          </div>
        )}
        {answer.blocks.length > 0 && (
          <div>
            <div className="eyebrow pb-1.5">Blocks sent, not drawn here</div>
            <div className="flex flex-wrap gap-1.5">
              {answer.blocks.map((block, index) => (
                <Badge key={index}>{block}</Badge>
              ))}
            </div>
          </div>
        )}

        {answer.citations.length > 0 && (
          <div>
            <div className="eyebrow pb-2">
              {answer.citations.length === 1 ? "1 citation" : `${answer.citations.length} citations`}
            </div>
            <ol className="space-y-3">
              {answer.citations.map((citation) => (
                <li key={citation.seq} className="grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-2">
                  <span className="mono tnum text-xs leading-5 text-ink-3">[{citation.ref}]</span>
                  <div className="min-w-0">
                    <div className="text-sm font-medium break-words text-ink">
                      {citation.title}
                      {citation.page != null && (
                        <span className="tnum pl-1.5 font-normal text-ink-3">p. {citation.page}</span>
                      )}
                    </div>
                    <blockquote className="mt-1.5 border-l border-line-strong pl-3 text-sm break-words whitespace-pre-wrap text-ink-2">
                      {citation.quote}
                    </blockquote>
                    <div className="flex items-center gap-1.5 pt-1.5 text-2xs text-ink-3">
                      <Check className="size-3.5 shrink-0" strokeWidth={1.75} aria-hidden />
                      <span>Found word for word in the source</span>
                      <Mono className="truncate pl-1 text-2xs text-ink-4">
                        clause {citation.clause_id.slice(0, 8)}
                      </Mono>
                    </div>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        )}

        <dl
          className={cn(
            "grid grid-cols-3 gap-x-4 gap-y-3 border-t border-line pt-4",
            running && "text-ink-2",
          )}
        >
          <Figure label="Time">{wall === null ? "—" : ms(wall)}</Figure>
          <Figure label="Steps">{num(totals.steps)}</Figure>
          <Figure label="Model calls">{num(totals.modelCalls)}</Figure>
          <Figure label="Tokens in">{totals.tokensIn === null ? "—" : num(totals.tokensIn)}</Figure>
          <Figure label="Tokens out">{totals.tokensOut === null ? "—" : num(totals.tokensOut)}</Figure>
          <Figure label="In the layers">{totals.steps === 0 ? "—" : ms(totals.serverMs)}</Figure>
        </dl>
        <p className="text-2xs text-ink-3">
          Model calls are the gateway calls plus embedding and reranking. Tokens are read from the log
          rows Conduit writes: counts only, never text.
        </p>
      </div>
    </Panel>
  );
}
