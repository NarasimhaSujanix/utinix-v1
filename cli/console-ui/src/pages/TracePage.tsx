// Ask one question and watch each layer's step as it happens: the same code path as the chat
// API, with every port recorded (cli/chat_trace.py).
import { Ban, Check, CornerDownLeft, LoaderCircle, Minus, Route, Square, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { AnswerPanel } from "@/features/trace/AnswerPanel";
import { LayerStrip } from "@/features/trace/LayerStrip";
import { followUpTurns, MAX_QUESTION, traces, useTraces } from "@/features/trace/store";
import { layerTimes, totals } from "@/features/trace/summary";
import { Timeline } from "@/features/trace/Timeline";
import type { Trace } from "@/features/trace/types";
import { ms } from "@/lib/format";
import { Button, cn, Empty, Kbd, PageHeader, Panel, Skeleton } from "@/ui";

/** The P0 acceptance questions of docs/GUIDE.md, plus ones that show a refusal and Hindi. */
const EXAMPLES: readonly { text: string; lang?: string }[] = [
  { text: "What is the fixed charge for a 6 kW domestic connection?" },
  { text: "How is an 11 kV feeder isolated for line work?" },
  { text: "How many days of maternity leave do contract staff get, and is it paid?" },
  { text: "Is there a separate night-time tariff for EV charging stations?" },
  { text: "What is the penalty for meter tampering?" },
  { text: "How many days of earned leave can staff accumulate?" },
  { text: "मीटर से छेड़छाड़ पर क्या जुर्माना है?", lang: "hi" },
  { text: "hello, how are you?" },
];

function TraceMark({ trace }: { trace: Trace }) {
  const props = { className: "size-3.5 shrink-0", strokeWidth: 1.75, "aria-hidden": true } as const;
  if (trace.status === "running") return <LoaderCircle {...props} className="size-3.5 shrink-0 animate-spin" />;
  if (trace.status === "cancelled") return <Minus {...props} />;
  if (trace.status === "failed") return <X {...props} className="size-3.5 shrink-0 text-down" />;
  return trace.answer.completed?.outcome === "refused" ? <Ban {...props} /> : <Check {...props} />;
}

function describe(trace: Trace): string {
  if (trace.status === "running") return "running";
  if (trace.status === "cancelled") return "cancelled";
  if (trace.status === "failed") return "failed";
  return trace.answer.completed?.outcome ?? "stopped";
}

function Recent({ all, selected, onSelect }: { all: readonly Trace[]; selected: number; onSelect: (trace: Trace) => void }) {
  return (
    <nav aria-label="Recent traces" className="flex items-center gap-1.5 overflow-x-auto py-0.5">
      <span className="eyebrow shrink-0 pr-1.5">Recent</span>
      {all.map((trace) => (
        <button
          key={trace.key}
          type="button"
          aria-pressed={trace.key === selected}
          aria-label={`${trace.question} (${describe(trace)})`}
          onClick={() => {
            onSelect(trace);
          }}
          className={cn(
            "flex h-7 max-w-64 shrink-0 items-center gap-1.5 rounded-md border px-2 text-xs transition-colors",
            trace.key === selected
              ? "border-line-strong bg-hover text-ink"
              : "border-line text-ink-2 hover:bg-hover hover:text-ink",
          )}
        >
          <TraceMark trace={trace} />
          <span className="truncate">{trace.question}</span>
          {trace.wallMs !== null && <span className="tnum shrink-0 text-ink-3">{ms(trace.wallMs)}</span>}
        </button>
      ))}
      <span className="ml-auto hidden shrink-0 pl-3 text-xs text-ink-3 xl:block">
        The last five, in memory only
      </span>
    </nav>
  );
}

function Explainer() {
  return (
    <Panel>
      <Empty icon={Route} title="No trace yet">
        <p>
          Ask a question, or pick one above. The page then shows every step the answer path takes,
          as it happens: who is asking (Keystone), which lane the question takes (Weave), each model
          call through the gateway and the log row it writes (Conduit), embedding and reranking
          (Cortex), the permission-filtered search (Vault), the model's raw reply and the
          word-for-word check of every quote.
        </p>
        <p className="pt-2">
          Each step is timed on the server and nested under the step that called it. An answer
          appears only when its quotes are verified; otherwise the trace shows a typed refusal and
          the step that caused it.
        </p>
      </Empty>
    </Panel>
  );
}

export default function TracePage() {
  const { traces: all, selected } = useTraces();
  const trace = all.find((entry) => entry.key === selected) ?? all[0] ?? null;
  const running = all.some((entry) => entry.status === "running");
  const [question, setQuestion] = useState("");
  const [followUp, setFollowUp] = useState(false);
  // Which steps are open, per trace: switching between traces keeps each one's view.
  const [opened, setOpened] = useState<ReadonlyMap<number, ReadonlySet<number>>>(new Map());

  // Esc stops a running trace from anywhere on the page.
  useEffect(() => {
    if (!running) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.defaultPrevented) traces.cancel();
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [running]);

  const times = useMemo(() => (trace ? layerTimes(trace.steps) : []), [trace]);
  const sums = useMemo(() => (trace ? totals(trace) : null), [trace]);
  const expanded = (trace && opened.get(trace.key)) ?? new Set<number>();
  const allOpen = trace !== null && trace.steps.length > 0 && expanded.size >= trace.steps.length;

  function setExpanded(key: number, next: ReadonlySet<number>) {
    setOpened((current) => new Map(current).set(key, next));
  }

  function ask(text: string) {
    setQuestion(text);
    traces.ask(text);
  }

  const trimmed = question.trim();
  // A follow-up continues the selected trace's chat, so Weave may rewrite it (ADR 0022).
  const earlier = trace ? followUpTurns(trace) : null;
  const after = followUp && earlier !== null && trace !== null ? trace : undefined;
  return (
    <>
      <PageHeader
        title="Trace"
        subtitle="Ask one question and watch each layer's step, live. This runs the same code as the chat API, with every port recorded."
      />

      <div className="space-y-4">
        <Panel>
          <form
            className="flex items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (trimmed !== "") traces.ask(trimmed, after);
            }}
          >
            <label htmlFor="trace-question" className="sr-only">
              Question
            </label>
            <input
              id="trace-question"
              type="text"
              autoComplete="off"
              spellCheck={false}
              maxLength={MAX_QUESTION}
              value={question}
              onChange={(event) => {
                setQuestion(event.target.value);
              }}
              placeholder="Ask about a policy, a tariff, a procedure…"
              className="h-9 min-w-0 flex-1 rounded-md border border-line bg-bg px-3 text-base text-ink transition-colors placeholder:text-ink-4 hover:border-line-strong"
            />
            {running ? (
              <Button icon={Square} onClick={traces.cancel} className="h-9">
                Stop
              </Button>
            ) : (
              <Button
                type="submit"
                variant="primary"
                icon={CornerDownLeft}
                disabled={trimmed === ""}
                className="h-9"
              >
                Ask
              </Button>
            )}
          </form>
          <label
            className={cn(
              "flex w-fit items-center gap-2 pt-3 text-xs",
              earlier === null ? "text-ink-4" : "cursor-pointer text-ink-2",
            )}
          >
            <input
              type="checkbox"
              checked={after !== undefined}
              disabled={earlier === null}
              onChange={(event) => {
                setFollowUp(event.target.checked);
              }}
              className="size-3.5 accent-current"
            />
            {earlier === null
              ? "Follow up: pick an answered trace to continue its chat"
              : `Follow up on the selected trace (${earlier.length} earlier turns)`}
          </label>
          <div className="flex flex-wrap items-center gap-1.5 pt-3">
            <span className="eyebrow pr-1.5">Try</span>
            {EXAMPLES.map((example) => (
              <button
                key={example.text}
                type="button"
                lang={example.lang}
                onClick={() => {
                  ask(example.text);
                }}
                className="h-6 rounded-md border border-line px-2 text-xs text-ink-2 transition-colors hover:border-line-strong hover:bg-hover hover:text-ink"
              >
                {example.text}
              </button>
            ))}
          </div>
          <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 pt-3 text-xs text-ink-3">
            <span>
              Asked as the dev user, a stand-in for a Keystone session. The question and the
              model's reply come to this page only; nothing is logged.
            </span>
            <span className="ml-auto flex shrink-0 items-center gap-1.5">
              <Kbd>Enter</Kbd> asks <Kbd>Esc</Kbd> stops
            </span>
          </p>
        </Panel>

        {all.length > 1 && trace && (
          <Recent
            all={all}
            selected={trace.key}
            onSelect={(entry) => {
              traces.select(entry.key);
              setQuestion(entry.question);
            }}
          />
        )}

        {trace === null || sums === null ? (
          <Explainer />
        ) : (
          <>
            {trace.steps.length > 0 && <LayerStrip times={times} running={trace.status === "running"} />}
            <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] xl:grid-cols-[minmax(0,1fr)_26rem]">
              <Panel
                flush
                title="Steps"
                hint={
                  trace.steps.length === 0
                    ? trace.question
                    : `${trace.steps.length} steps, nested under the step that called them` +
                      (sums.failed > 0 ? ` · ${sums.failed} did not pass` : "")
                }
                actions={
                  trace.steps.length > 0 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setExpanded(
                          trace.key,
                          allOpen ? new Set() : new Set(trace.steps.map((step) => step.id)),
                        );
                      }}
                    >
                      {allOpen ? "Collapse all" : "Expand all"}
                    </Button>
                  )
                }
              >
                {trace.steps.length > 0 ? (
                  <Timeline
                    trace={trace}
                    longestMs={sums.longestMs}
                    expanded={expanded}
                    onToggle={(id) => {
                      const next = new Set(expanded);
                      if (!next.delete(id)) next.add(id);
                      setExpanded(trace.key, next);
                    }}
                  />
                ) : trace.status === "running" ? (
                  <div className="space-y-3 p-4" role="status" aria-label="Waiting for the first step">
                    <Skeleton className="h-8 w-full" />
                    <Skeleton className="h-8 w-full" />
                    <Skeleton className="h-8 w-2/3" />
                  </div>
                ) : (
                  <Empty title="No step ran">
                    {trace.error ??
                      (trace.status === "cancelled"
                        ? "The trace was stopped before its first step."
                        : "The stream ended without a step.")}
                  </Empty>
                )}
              </Panel>
              <AnswerPanel trace={trace} totals={sums} />
            </div>
          </>
        )}
      </div>
    </>
  );
}
