// The steps of one trace as a tree: a row per begin/end pair, indented under the step that was
// open when it began. Text from the models is drawn as plain text, never as markup.
import { Check, ChevronRight, LoaderCircle, Minus, X } from "lucide-react";
import { num } from "@/lib/format";
import { cn } from "@/ui";
import { layerOf } from "./summary";
import type { Step, Trace } from "./types";
import { useNow } from "./useNow";

function Guides({ depth }: { depth: number }) {
  return (
    <>
      {Array.from({ length: depth }, (_unused, level) => (
        <span
          key={level}
          aria-hidden
          className="relative w-5 shrink-0 before:absolute before:inset-y-0 before:left-[1.125rem] before:w-px before:bg-line"
        />
      ))}
    </>
  );
}

function StepStatus({ step, live }: { step: Step; live: boolean }) {
  if (step.end) {
    return step.end.ok ? (
      <Check className="size-4 text-ink-2" strokeWidth={1.75} role="img" aria-label="Passed" />
    ) : (
      <X className="size-4 text-down" strokeWidth={1.75} role="img" aria-label="Did not pass" />
    );
  }
  return live ? (
    <LoaderCircle className="size-4 animate-spin text-ink-2" strokeWidth={1.75} role="img" aria-label="Running" />
  ) : (
    <Minus className="size-4 text-ink-4" strokeWidth={1.75} role="img" aria-label="Did not finish" />
  );
}

function StepDetails({ step, sinceAsk }: { step: Step; sinceAsk: number }) {
  const end = step.end;
  return (
    <div className="min-w-0 flex-1 space-y-3 pt-1 pr-4 pb-4 pl-[2.375rem]">
      <div className="space-y-1">
        {step.detail !== "" && <p className="text-xs text-ink-2">{step.detail}</p>}
        {end && end.result !== "" && (
          <p className={cn("text-sm break-words", end.ok ? "text-ink" : "text-down")}>{end.result}</p>
        )}
        <p className="mono tnum text-2xs text-ink-3">
          step {step.id} · {step.layer} · began {num(Math.max(0, Math.round(sinceAsk)))} ms after ask
        </p>
      </div>
      {end && end.items.length > 0 && (
        <dl
          tabIndex={0}
          aria-label={`${step.title}: ${end.items.length} details`}
          className="grid max-h-80 grid-cols-[fit-content(13rem)_minmax(0,1fr)] overflow-y-auto rounded-md border border-line bg-bg"
        >
          {end.items.map((item, index) => (
            <div
              key={index}
              className="col-span-2 grid grid-cols-subgrid gap-x-4 border-b border-line px-3 py-1.5 last:border-b-0"
            >
              <dt className="mono tnum text-2xs leading-[1.125rem] break-words text-ink-3">{item.label}</dt>
              <dd className="mono max-h-32 overflow-y-auto text-xs break-words whitespace-pre-wrap text-ink">
                {item.value}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {end && end.raw !== null && end.raw !== "" && (
        <div>
          <div className="eyebrow pb-1.5">What the model returned</div>
          <pre
            tabIndex={0}
            className="mono max-h-72 overflow-auto rounded-md border border-line bg-bg p-3 text-xs break-words whitespace-pre-wrap text-ink-2"
          >
            {end.raw}
          </pre>
        </div>
      )}
    </div>
  );
}

function StepRow({
  step,
  live,
  now,
  scale,
  startedAt,
  open,
  onToggle,
}: {
  step: Step;
  live: boolean;
  now: number;
  scale: number;
  startedAt: number;
  open: boolean;
  onToggle: () => void;
}) {
  const layer = layerOf(step.layer);
  const end = step.end;
  const elapsed = end ? end.ms : live ? Math.max(0, now - step.beganAt) : null;
  const width = elapsed === null || scale <= 0 ? 0 : Math.min(100, Math.max(1.5, (elapsed / scale) * 100));
  const second = end ? end.result : live ? "Running" : "Did not finish";
  const panel = `trace-step-${step.id}`;
  return (
    <li className="border-b border-line last:border-b-0">
      <div className="flex items-stretch">
        <Guides depth={step.depth} />
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panel}
          onClick={onToggle}
          className="grid min-w-0 flex-1 grid-cols-[0.875rem_7rem_minmax(0,1fr)_5rem_4.5rem_1rem] items-center gap-x-3 py-2 pr-4 pl-3 text-left transition-colors hover:bg-hover focus-visible:-outline-offset-2"
        >
          <ChevronRight
            aria-hidden
            strokeWidth={1.75}
            className={cn("size-3.5 text-ink-4 transition-transform", open && "rotate-90")}
          />
          <span className="flex min-w-0 items-center gap-2 text-xs text-ink-2">
            <layer.icon className="size-4 shrink-0" strokeWidth={1.75} aria-hidden />
            <span className="truncate">{layer.name}</span>
          </span>
          <span className="min-w-0">
            <span className="flex min-w-0 items-baseline gap-2">
              <span className="max-w-full shrink-0 truncate text-sm font-medium text-ink">{step.title}</span>
              <span className="min-w-0 truncate text-xs text-ink-3">{step.detail}</span>
            </span>
            <span
              className={cn(
                "block truncate text-xs",
                end ? (end.ok ? "text-ink-2" : "text-down") : "text-ink-4",
              )}
            >
              {second === "" ? " " : second}
            </span>
          </span>
          <span aria-hidden className="h-1 rounded-full bg-line">
            <span
              className={cn("block h-full rounded-full", end ? "bg-ink-2" : "animate-pulse-slow bg-ink-4")}
              style={{ width: `${width}%` }}
            />
          </span>
          <span className="mono tnum text-right text-xs text-ink-2">
            {elapsed === null ? "—" : `${num(Math.round(elapsed))} ms`}
          </span>
          <StepStatus step={step} live={live} />
        </button>
      </div>
      {open && (
        <div id={panel} className="flex items-stretch">
          <Guides depth={step.depth} />
          <StepDetails step={step} sinceAsk={step.beganAt - startedAt} />
        </div>
      )}
    </li>
  );
}

export function Timeline({
  trace,
  longestMs,
  expanded,
  onToggle,
}: {
  trace: Trace;
  longestMs: number;
  expanded: ReadonlySet<number>;
  onToggle: (id: number) => void;
}) {
  const running = trace.status === "running";
  const now = useNow(running, 100);
  // Bars are scaled to the longest step; a step still running can be the longest.
  const scale = trace.steps.reduce(
    (longest, step) => (running && !step.end ? Math.max(longest, now - step.beganAt) : longest),
    longestMs,
  );
  return (
    <ol aria-label="Steps, in the order they began">
      {trace.steps.map((step) => (
        <StepRow
          key={step.id}
          step={step}
          live={running && !step.end}
          now={now}
          scale={scale}
          startedAt={trace.startedAt}
          open={expanded.has(step.id)}
          onToggle={() => {
            onToggle(step.id);
          }}
        />
      ))}
    </ol>
  );
}
