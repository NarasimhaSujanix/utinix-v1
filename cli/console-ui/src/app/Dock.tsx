// The dock: output of every command run from the page, one tab per command. The Shell shows it at
// the bottom of the window; any button, the palette and the terminal feed it through the job store.
import { Check, CircleStop, Eraser, LoaderCircle, SquareTerminal, X } from "lucide-react";
import { memo, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { toast } from "sonner";
import { commandText } from "@/features/terminal/args";
import { Elapsed } from "@/features/terminal/Elapsed";
import { cancelJob, echoLine, exitLine } from "@/features/terminal/jobText";
import { ms } from "@/lib/format";
import { jobs, useJobStore, type LiveJob } from "@/lib/jobs";
import { Button, cn, Empty, IconButton, Kbd } from "@/ui";
import { XTerm, type XTermHandle } from "@/ui/XTerm";

const DEFAULT_HEIGHT = 288;
const MIN_HEIGHT = 160;
const MAX_SHARE = 0.7;

function clampHeight(height: number): number {
  return Math.round(Math.min(window.innerHeight * MAX_SHARE, Math.max(MIN_HEIGHT, height)));
}

function StateMark({ job }: { job: LiveJob }) {
  if (job.state === "running") {
    return <LoaderCircle className="size-3.5 shrink-0 animate-spin text-ink-2" aria-label="Running" />;
  }
  if (job.state === "done") {
    return <Check className="size-3.5 shrink-0 text-ink-3" strokeWidth={1.75} aria-label="Finished" />;
  }
  return <X className="size-3.5 shrink-0 text-down" strokeWidth={2} aria-label="Failed" />;
}

// Memoised: the store publishes on every chunk of output, and only the running job's tab changes.
const JobTab = memo(function JobTab({ job, selected }: { job: LiveJob; selected: boolean }) {
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [selected]);
  return (
    <button
      ref={ref}
      type="button"
      role="tab"
      id={`dock-tab-${job.key}`}
      aria-selected={selected}
      aria-controls="dock-output"
      tabIndex={selected ? 0 : -1}
      onClick={() => {
        jobs.show(job.key);
      }}
      className={cn(
        "flex h-7 max-w-72 shrink-0 items-center gap-2 rounded-md px-2 text-xs transition-colors",
        selected ? "bg-hover text-ink" : "text-ink-3 hover:bg-hover hover:text-ink-2",
      )}
    >
      <StateMark job={job} />
      <span className="mono truncate">utinix {commandText(job.args)}</span>
      {job.state === "running" ? (
        <span className="tnum shrink-0 text-ink-3">
          <Elapsed since={job.startedAt} />
        </span>
      ) : (
        job.ms !== null && <span className="tnum shrink-0 text-ink-3">{ms(job.ms)}</span>
      )}
    </button>
  );
});

/** The terminal for one job: what it has printed so far, then whatever arrives. */
const Output = memo(function Output({ jobKey, finished }: { jobKey: number; finished: boolean }) {
  const term = useRef<XTermHandle>(null);
  const closedFor = useRef<number | null>(null);

  useEffect(() => {
    const terminal = term.current;
    const job = jobs.get().jobs.find((entry) => entry.key === jobKey);
    if (!terminal || !job) return;
    closedFor.current = null;
    terminal.clear();
    terminal.write(echoLine(job.args));
    terminal.write(job.output);
    return jobs.onData((key, data) => {
      if (key === jobKey) terminal.write(data);
    });
  }, [jobKey]);

  useEffect(() => {
    const job = jobs.get().jobs.find((entry) => entry.key === jobKey);
    if (!finished || !job || closedFor.current === jobKey) return;
    closedFor.current = jobKey;
    const open = job.output !== "" && !job.output.endsWith("\n");
    term.current?.write(`${open ? "\n" : ""}${exitLine(job)}`);
  }, [jobKey, finished]);

  return <XTerm ref={term} label="Command output" surface="surface" />;
});

export function Dock() {
  const { dockOpen, jobs: all, activeKey } = useJobStore();
  const [height, setHeight] = useState(DEFAULT_HEIGHT);
  const [clearedThrough, setClearedThrough] = useState(0);
  const [cancelling, setCancelling] = useState<number | null>(null);
  const section = useRef<HTMLElement>(null);
  const dragging = useRef(false);

  useEffect(() => {
    const onResize = () => {
      setHeight(clampHeight);
    };
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
    };
  }, []);

  if (!dockOpen) return null;

  const shown = all.filter((job) => job.key > clearedThrough || job.state === "running");
  const active = shown.find((job) => job.key === activeKey) ?? shown[0];
  const finishedCount = shown.filter((job) => job.state !== "running").length;

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    dragging.current = true;
    event.currentTarget.setPointerCapture(event.pointerId);
    event.preventDefault();
  }
  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    if (!dragging.current) return;
    const bottom = section.current?.getBoundingClientRect().bottom ?? window.innerHeight;
    setHeight(clampHeight(bottom - event.clientY));
  }
  function onPointerUp(event: PointerEvent<HTMLDivElement>) {
    dragging.current = false;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }
  function onHandleKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowUp") setHeight((current) => clampHeight(current + 32));
    else if (event.key === "ArrowDown") setHeight((current) => clampHeight(current - 32));
    else if (event.key === "Home") setHeight(clampHeight(Number.POSITIVE_INFINITY));
    else if (event.key === "End") setHeight(MIN_HEIGHT);
    else if (event.key === "Enter") setHeight(clampHeight(DEFAULT_HEIGHT));
    else return;
    event.preventDefault();
  }
  function onTabsKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const index = shown.findIndex((job) => job.key === active?.key);
    const next = shown[index + (event.key === "ArrowRight" ? 1 : -1)];
    if (!next) return;
    event.preventDefault();
    jobs.show(next.key);
    document.getElementById(`dock-tab-${next.key}`)?.focus();
  }
  async function cancel(job: LiveJob) {
    setCancelling(job.key);
    const problem = await cancelJob(job);
    setCancelling(null);
    if (problem !== null) toast.error("Could not cancel the command", { description: problem });
  }

  return (
    <section
      ref={section}
      aria-label="Command output"
      style={{ height }}
      className="relative flex shrink-0 flex-col border-t border-line bg-surface"
    >
      <div
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize the output panel. Arrow keys resize, Enter resets."
        aria-valuenow={height}
        aria-valuemin={MIN_HEIGHT}
        aria-valuemax={Math.round(window.innerHeight * MAX_SHARE)}
        tabIndex={0}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onDoubleClick={() => {
          setHeight(clampHeight(DEFAULT_HEIGHT));
        }}
        onKeyDown={onHandleKey}
        className="group absolute inset-x-0 -top-1 z-10 flex h-2 cursor-row-resize touch-none items-center"
      >
        <span className="h-px w-full bg-transparent transition-colors group-hover:bg-line-strong group-focus-visible:bg-ink-3 group-active:bg-ink-3" />
      </div>

      <header className="flex h-9 shrink-0 items-center gap-1 border-b border-line pr-1.5 pl-2">
        {shown.length === 0 ? (
          <span className="eyebrow flex-1 px-1">Output</span>
        ) : (
          <div
            role="tablist"
            aria-label="Recent commands"
            onKeyDown={onTabsKey}
            className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto [scrollbar-width:none]"
          >
            {shown.map((job) => (
              <JobTab key={job.key} job={job} selected={job.key === active?.key} />
            ))}
          </div>
        )}
        {active?.state === "running" && (
          <Button
            size="sm"
            variant="ghost"
            icon={CircleStop}
            busy={cancelling === active.key}
            disabled={active.id === null}
            onClick={() => {
              void cancel(active);
            }}
          >
            Cancel
          </Button>
        )}
        <IconButton
          icon={Eraser}
          label="Clear finished commands"
          disabled={finishedCount === 0}
          onClick={() => {
            setClearedThrough(all.reduce((max, job) => Math.max(max, job.key), clearedThrough));
          }}
        />
        <IconButton
          icon={X}
          label="Close (Ctrl `)"
          onClick={() => {
            jobs.setDock(false);
          }}
        />
      </header>

      <div
        id="dock-output"
        role="tabpanel"
        aria-labelledby={active ? `dock-tab-${active.key}` : undefined}
        className="min-h-0 flex-1"
      >
        {active ? (
          <Output jobKey={active.key} finished={active.state !== "running"} />
        ) : (
          <div className="flex h-full items-center justify-center overflow-y-auto">
            <Empty
              icon={SquareTerminal}
              title={all.length === 0 ? "No command has run yet" : "Output cleared"}
            >
              Start, stop and check buttons on any page print their output here. Press{" "}
              <Kbd>⌘K</Kbd> to run a command.
            </Empty>
          </div>
        )}
      </div>
    </section>
  );
}
