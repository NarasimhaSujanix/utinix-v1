// The synthetic live feed and the three maintenance commands. Every button runs `utinix synth …`
// through the job store, so the output is in the dock; when the overview lists the feed as a
// service, its own controls (pause and resume included) are used instead.
import { Pause, Play, RefreshCcw, Square, StepForward, type LucideIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import type { DataOverview, Service } from "@/api/types";
import { ServiceControls, ServiceState } from "@/features/services/ServiceControls";
import { num } from "@/lib/format";
import { jobs, useJobStore } from "@/lib/jobs";
import { Badge, Button, ConfirmDialog, Mono, Panel, StatusDot, Tooltip } from "@/ui";
import { when } from "./format";

export const FEED_SERVICE = "bedrock.synth-live";

async function run(args: string[], done: string): Promise<void> {
  const job = await jobs.run(args);
  if (job.state === "done") toast(done);
  else {
    toast.error(`utinix ${args.join(" ")} failed`, {
      description: job.error ?? `Exit code ${String(job.code)}. The output is in the dock.`,
    });
  }
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="eyebrow">{label}</dt>
      <dd className="tnum pt-0.5 text-sm text-ink">{children}</dd>
    </div>
  );
}

function Task({
  title,
  command,
  children,
  action,
}: {
  title: ReactNode;
  command: string;
  children: ReactNode;
  action: ReactNode;
}) {
  return (
    <li className="flex items-center gap-4 border-t border-line px-4 py-3">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
          {title}
          <Mono className="font-normal">utinix {command}</Mono>
        </div>
        <p className="pt-0.5 text-xs text-ink-2">{children}</p>
      </div>
      {action}
    </li>
  );
}

export function LiveFeed({
  live,
  service,
}: {
  /** undefined while the data overview is loading or failed: the controls still work. */
  live: DataOverview["live"] | undefined;
  service: Service | undefined;
}) {
  const [confirmReset, setConfirmReset] = useState(false);
  const { jobs: all } = useJobStore();
  const active = all.filter((job) => job.state === "running" && job.args[0] === "synth");
  const busy = active.length > 0;
  const doing = (sub: string) => active.some((job) => job.args[1] === sub);
  const tick = live?.last_tick != null ? when(live.last_tick) : null;

  const feedButton = (label: string, icon: LucideIcon, sub: string, done: string) => (
    <Button
      icon={icon}
      disabled={busy}
      busy={doing(sub)}
      onClick={() => void run(["synth", sub], done)}
    >
      {label}
    </Button>
  );

  return (
    <Panel
      flush
      title="Live feed"
      hint="Keeps the three sources moving: writes new readings, bills and events up to the clock"
      actions={
        service ? (
          <ServiceState service={service} />
        ) : live ? (
          <span className="inline-flex items-center gap-2 text-sm whitespace-nowrap">
            <StatusDot tone={live.running ? "up" : "idle"} />
            <span className={live.running ? "text-ink" : "text-ink-2"}>
              {live.running ? "Running" : "Stopped"}
            </span>
          </span>
        ) : (
          <span className="text-xs text-ink-3">State not known</span>
        )
      }
    >
      <div className="space-y-4 p-4">
        <dl className="grid grid-cols-2 gap-4">
          <Fact label="Last tick">
            {tick ? (
              <>
                {tick.text}
                {tick.age !== null && <span className="pl-1.5 text-xs text-ink-3">{tick.age}</span>}
              </>
            ) : (
              <span className="text-ink-3">{live ? "None in its log" : "—"}</span>
            )}
          </Fact>
          <Fact label="Ticks in its log">{live ? num(live.ticks) : <span className="text-ink-3">—</span>}</Fact>
        </dl>
        <div className="flex flex-wrap items-center gap-2">
          {service ? (
            <ServiceControls service={service} variant="buttons" />
          ) : (
            <>
              {feedButton("Start", Play, "live", "Live feed started")}
              {feedButton("Stop", Square, "live-stop", "Live feed stopped")}
              <Tooltip label="Pause freezes the process in place. It is offered when the console lists the feed as a service.">
                <span tabIndex={0} className="rounded-md">
                  <Button icon={Pause} disabled>
                    Pause
                  </Button>
                </span>
              </Tooltip>
            </>
          )}
          {feedButton("Run once", StepForward, "live-once", "Sources caught up to the clock")}
        </div>
        <p className="text-xs text-ink-3">
          Run once catches the sources up to the clock a single time and exits; it works whether the
          feed is running or not.
        </p>
      </div>

      <ul aria-label="Maintenance">
        <Task
          title="Check consistency"
          command="synth check"
          action={
            <Button
              disabled={busy}
              busy={doing("check")}
              onClick={() => void run(["synth", "check"], "Consistency check passed")}
            >
              Check
            </Button>
          }
        >
          Runs the consistency checks in every source database: bills against readings, staff
          against offices, and the rest.
        </Task>
        <Task
          title="Recompute answer keys"
          command="synth keys"
          action={
            <Button
              disabled={busy}
              busy={doing("keys")}
              onClick={() => void run(["synth", "keys"], "Answer keys recomputed")}
            >
              Recompute
            </Button>
          }
        >
          Works out the expected answers for the EX cases from the data as it stands now.
        </Task>
        <Task
          title={
            <>
              Rebuild from scratch <Badge tone="warn">Slow</Badge>
            </>
          }
          command="synth reset"
          action={
            <Button
              variant="danger"
              icon={RefreshCcw}
              disabled={busy}
              busy={doing("reset")}
              onClick={() => {
                setConfirmReset(true);
              }}
            >
              Rebuild
            </Button>
          }
        >
          Drops HRMS, billing and TrueRead and builds them again from the seed. Takes several
          minutes; anything reading the sources fails meanwhile.
        </Task>
      </ul>

      <ConfirmDialog
        open={confirmReset}
        onOpenChange={setConfirmReset}
        title="Rebuild the three source databases?"
        confirmLabel="Drop and rebuild"
        danger
        onConfirm={() => void run(["synth", "reset"], "Source databases rebuilt")}
      >
        <p>
          This drops HRMS, billing and TrueRead and generates them again from the seed. Everything
          the live feed has written since the last build is lost.
        </p>
        <p className="pt-2">
          It takes several minutes. The live feed and anything reading the sources fail until it
          finishes. Utinix's own database is not touched.
        </p>
      </ConfirmDialog>
    </Panel>
  );
}
