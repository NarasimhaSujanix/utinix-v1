// Whole-stack actions: each button runs one `utinix` command through the job store, so its
// output is in the dock. A button waits while a command on the same part is running.
import { Play, Square, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmCommand, type CommandRequest } from "@/features/terminal/ConfirmCommand";
import { jobs, useBusy } from "@/lib/jobs";
import { Button } from "@/ui";

interface Bulk {
  id: string;
  label: string;
  args: string[];
  /** Commands that start with these words must finish first. */
  part: string[];
  icon: LucideIcon;
  done: string;
  primary?: boolean;
  /** Set on the stopping ones: what is asked before running. */
  confirm?: { title: string; note: string };
}

const EVERYTHING = ["up"];

const BULK: readonly Bulk[] = [
  {
    id: "up",
    label: "Start everything",
    args: ["up"],
    part: ["up"],
    icon: Play,
    done: "Everything is started",
    primary: true,
  },
  {
    id: "models-up",
    label: "Start models",
    args: ["models", "up"],
    part: ["models"],
    icon: Play,
    done: "Models started",
  },
  {
    id: "models-down",
    label: "Stop models",
    args: ["models", "down"],
    part: ["models"],
    icon: Square,
    done: "Models stopped",
    confirm: {
      title: "Stop the models",
      note: "Unloads every Forge model and frees its memory. Chat cannot answer until they are started again, which takes about two minutes.",
    },
  },
  {
    id: "pulse-up",
    label: "Start Pulse",
    args: ["pulse", "up"],
    part: ["pulse"],
    icon: Play,
    done: "Pulse started",
  },
  {
    id: "pulse-down",
    label: "Stop Pulse",
    args: ["pulse", "down"],
    part: ["pulse"],
    icon: Square,
    done: "Pulse stopped",
    confirm: {
      title: "Stop Pulse",
      note: "Stops Grafana, Prometheus and the rest of monitoring. Nothing is measured or alerted on while it is down. Stored metrics and logs are kept.",
    },
  },
];

async function run(bulk: Bulk): Promise<void> {
  const job = await jobs.run(bulk.args);
  if (job.state === "done") {
    toast(bulk.done);
  } else {
    toast.error(`${bulk.label} failed`, {
      description: job.error ?? `Exit code ${String(job.code)}. The output is in the dock.`,
    });
  }
}

function BulkButton({ bulk, onAsk }: { bulk: Bulk; onAsk: (request: CommandRequest) => void }) {
  const running = useBusy(bulk.args);
  const partBusy = useBusy(bulk.part);
  const everythingBusy = useBusy(EVERYTHING);
  return (
    <Button
      icon={bulk.icon}
      variant={bulk.primary === true ? "primary" : "secondary"}
      busy={running}
      disabled={partBusy || everythingBusy}
      onClick={() => {
        if (bulk.confirm) {
          onAsk({
            title: bulk.confirm.title,
            args: bulk.args,
            note: bulk.confirm.note,
            confirmLabel: bulk.label,
            danger: true,
          });
        } else {
          void run(bulk);
        }
      }}
    >
      {bulk.label}
    </Button>
  );
}

export function BulkActions() {
  const [asking, setAsking] = useState<CommandRequest | null>(null);
  return (
    <div role="group" aria-label="Actions on the whole stack" className="flex flex-wrap items-center gap-2">
      {BULK.map((bulk, index) => (
        <span key={bulk.id} className="flex items-center gap-2">
          {(index === 1 || index === 3) && <span aria-hidden className="h-4 w-px bg-line" />}
          <BulkButton bulk={bulk} onAsk={setAsking} />
        </span>
      ))}
      <ConfirmCommand
        request={asking}
        onClose={() => {
          setAsking(null);
        }}
        onConfirm={(request) => {
          const bulk = BULK.find((entry) => entry.args.join(" ") === request.args.join(" "));
          if (bulk) void run(bulk);
        }}
      />
    </div>
  );
}
