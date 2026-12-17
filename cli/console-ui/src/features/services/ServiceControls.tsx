// Start, stop, pause, resume and restart for one service. Used wherever a service is shown, so
// the same action looks and behaves the same on every page. Each button runs a `utinix` command
// through the job store; the output appears in the dock.
import { Pause, Play, RotateCw, Square, StepForward } from "lucide-react";
import { useState, useSyncExternalStore } from "react";
import { toast } from "sonner";
import type { Service, ServiceAction } from "@/api/types";
import { jobs, useJobStore } from "@/lib/jobs";
import { SERVICE_LABEL, serviceTone } from "@/lib/layers";
import { Button, ConfirmDialog, IconButton, StatusDot } from "@/ui";

export const SERVICE_ACTION = {
  start: { icon: Play, label: "Start", done: "started" },
  stop: { icon: Square, label: "Stop", done: "stopped" },
  restart: { icon: RotateCw, label: "Restart", done: "restarted" },
  pause: { icon: Pause, label: "Pause", done: "paused" },
  resume: { icon: StepForward, label: "Resume", done: "resumed" },
} as const satisfies Record<ServiceAction, unknown>;

/** The order actions are offered in, everywhere. */
export const ACTION_ORDER: readonly ServiceAction[] = ["start", "resume", "pause", "restart", "stop"];

/** What each action means, in one line, for the confirmation and the tooltip. */
export function explain(action: ServiceAction, service: Service): string {
  switch (action) {
    case "start":
      return `Runs \`utinix ${service.start_command}\`.`;
    case "stop":
      return service.kind === "model"
        ? "Unloads the model and frees its memory. Starting it again takes about two minutes."
        : "Stops it. Its data is kept.";
    case "restart":
      return service.kind === "model"
        ? "Unloads and reloads the model: about two minutes without it."
        : "Stops it and starts it again.";
    case "pause":
      return "Freezes it in place: it keeps its memory and its port but answers nothing until resumed.";
    case "resume":
      return "Lets it run again from where it was frozen.";
  }
}

// Which services have an action in flight. The job store renames a job's args once the server
// answers, so "is this service busy" is tracked here, from the click to the exit.
const acting = new Map<string, number>();
const actingListeners = new Set<() => void>();

function setActing(id: string, delta: 1 | -1): void {
  const count = (acting.get(id) ?? 0) + delta;
  if (count > 0) acting.set(id, count);
  else acting.delete(id);
  actingListeners.forEach((listener) => {
    listener();
  });
}

function subscribeActing(listener: () => void): () => void {
  actingListeners.add(listener);
  return () => actingListeners.delete(listener);
}

/** True while an action on this service, started from any page, is still running. */
export function useServiceBusy(id: string): boolean {
  const here = useSyncExternalStore(subscribeActing, () => acting.has(id));
  const { jobs: live } = useJobStore();
  return here || live.some((job) => job.state === "running" && job.args[1] === id);
}

export async function runAction(service: Service, action: ServiceAction): Promise<void> {
  setActing(service.id, 1);
  let job;
  try {
    job = await jobs.service(service.id, action);
  } finally {
    setActing(service.id, -1);
  }
  if (job.state === "done") {
    toast(`${service.name} ${SERVICE_ACTION[action].done}`);
  } else {
    toast.error(`${SERVICE_ACTION[action].label} ${service.name} failed`, {
      description: job.error ?? `Exit code ${String(job.code)}. The output is in the dock.`,
    });
  }
}

/** Stopping, restarting or pausing something the answer path needs asks first; the rest act at once. */
export function needsConfirm(service: Service, action: ServiceAction): boolean {
  return (action === "stop" || action === "restart" || action === "pause") && service.required;
}

export interface ServiceRequest {
  service: Service;
  action: ServiceAction;
}

/** The question asked before a required service is stopped, restarted or paused. */
export function ConfirmServiceAction({
  request,
  onClose,
}: {
  request: ServiceRequest | null;
  onClose: () => void;
}) {
  return (
    <ConfirmDialog
      open={request !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={request ? `${SERVICE_ACTION[request.action].label} ${request.service.name}?` : ""}
      confirmLabel={request ? SERVICE_ACTION[request.action].label : ""}
      danger={request?.action === "stop"}
      onConfirm={() => {
        if (request) void runAction(request.service, request.action);
      }}
    >
      {request && (
        <>
          <p>{explain(request.action, request.service)}</p>
          <p className="pt-2">The answer path needs this service: chat will not answer meanwhile.</p>
        </>
      )}
    </ConfirmDialog>
  );
}

export function ServiceControls({
  service,
  variant = "icons",
}: {
  service: Service;
  /** icons: a compact row for tables. buttons: labelled, for a detail view. */
  variant?: "icons" | "buttons";
}) {
  const [confirm, setConfirm] = useState<ServiceAction | null>(null);
  const busy = useServiceBusy(service.id);
  const actions = ACTION_ORDER.filter((action) => service.actions.includes(action));

  function act(action: ServiceAction) {
    if (needsConfirm(service, action)) setConfirm(action);
    else void runAction(service, action);
  }

  if (actions.length === 0) return <span className="text-xs text-ink-4">—</span>;
  return (
    <div className="flex items-center gap-0.5">
      {actions.map((action) =>
        variant === "icons" ? (
          <IconButton
            key={action}
            icon={SERVICE_ACTION[action].icon}
            label={`${SERVICE_ACTION[action].label} ${service.name}`}
            disabled={busy}
            onClick={() => {
              act(action);
            }}
          />
        ) : (
          <Button
            key={action}
            icon={SERVICE_ACTION[action].icon}
            variant={action === "stop" ? "danger" : "secondary"}
            disabled={busy}
            onClick={() => {
              act(action);
            }}
            className="mr-1.5"
          >
            {SERVICE_ACTION[action].label}
          </Button>
        ),
      )}
      <ConfirmServiceAction
        request={confirm ? { service, action: confirm } : null}
        onClose={() => {
          setConfirm(null);
        }}
      />
    </div>
  );
}

/** The dot and word for a service's state, the same everywhere. An optional service that is not
 * running is not trouble: it reads as a quiet ring, not as a red dot. */
export function ServiceState({ service }: { service: Service }) {
  const tone = serviceTone(service.state, service.required);
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <StatusDot tone={tone} pulse={service.state === "starting" || service.state === "stopping"} />
      <span
        className={
          tone === "down"
            ? "text-down"
            : tone === "warn"
              ? "text-warn"
              : tone === "idle"
                ? "text-ink-3"
                : "text-ink"
        }
      >
        {service.state === "down" && !service.required
          ? "Not running"
          : SERVICE_LABEL[service.state]}
      </span>
    </span>
  );
}
