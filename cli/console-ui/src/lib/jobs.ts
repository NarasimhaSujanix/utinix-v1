// Running `utinix` commands from the page. One store, used by every button, the command palette,
// the dock and the terminal: a command started anywhere shows its output everywhere.
import { useSyncExternalStore } from "react";
import { streamJson } from "@/api/client";
import type { JobEvent, ServiceAction } from "@/api/types";

export interface LiveJob {
  key: number; // local id, stable from the click
  id: string | null; // server job id, once the stream starts
  args: string[];
  output: string; // everything so far (may contain ANSI codes)
  state: "running" | "done" | "failed";
  code: number | null;
  ms: number | null;
  error: string | null; // why it could not run at all (refused, busy, network)
  startedAt: number;
}

interface Snapshot {
  jobs: readonly LiveJob[]; // newest first, at most 30
  activeKey: number | null; // the job the dock shows
  dockOpen: boolean;
}

type DataListener = (key: number, data: string) => void;

let snapshot: Snapshot = { jobs: [], activeKey: null, dockOpen: false };
let nextKey = 1;
const listeners = new Set<() => void>();
const dataListeners = new Set<DataListener>();
const finishListeners = new Set<(job: LiveJob) => void>();

function publish(next: Snapshot): void {
  snapshot = next;
  listeners.forEach((listener) => {
    listener();
  });
}

function patch(key: number, change: Partial<LiveJob>): LiveJob | undefined {
  let updated: LiveJob | undefined;
  publish({
    ...snapshot,
    jobs: snapshot.jobs.map((job) => {
      if (job.key !== key) return job;
      updated = { ...job, ...change };
      return updated;
    }),
  });
  return updated;
}

async function start(path: string, body: unknown, args: string[]): Promise<LiveJob> {
  const key = nextKey++;
  const job: LiveJob = {
    key,
    id: null,
    args,
    output: "",
    state: "running",
    code: null,
    ms: null,
    error: null,
    startedAt: Date.now(),
  };
  publish({ jobs: [job, ...snapshot.jobs].slice(0, 30), activeKey: key, dockOpen: true });
  let output = "";
  let final: LiveJob | undefined;
  try {
    await streamJson<JobEvent>(path, body, (event) => {
      if (event.t === "start") {
        patch(key, { id: event.job, args: event.args });
      } else if (event.t === "out") {
        output += event.data;
        dataListeners.forEach((listener) => {
          listener(key, event.data);
        });
        patch(key, { output });
      } else {
        final = patch(key, {
          state: event.code === 0 ? "done" : "failed",
          code: event.code,
          ms: event.ms,
        });
      }
    });
    final ??= patch(key, { state: "failed", error: "The command ended without an exit code." });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    final = patch(key, { state: "failed", error: message });
  }
  const done = final ?? job;
  finishListeners.forEach((listener) => {
    listener(done);
  });
  return done;
}

export const jobs = {
  /** Run `utinix <args>`. Resolves when it exits; never rejects (see `LiveJob.error`). */
  run: (args: string[]): Promise<LiveJob> => start("/api/v2/run", { args }, args),
  /** Start, stop, restart, pause or resume one service by its id. */
  service: (id: string, action: ServiceAction): Promise<LiveJob> =>
    start(`/api/v2/services/${encodeURIComponent(id)}/${action}`, {}, [action, id]),
  show: (key: number): void => {
    publish({ ...snapshot, activeKey: key, dockOpen: true });
  },
  setDock: (open: boolean): void => {
    publish({ ...snapshot, dockOpen: open });
  },
  toggleDock: (): void => {
    publish({ ...snapshot, dockOpen: !snapshot.dockOpen });
  },
  /** Raw output as it arrives, for a terminal to write without re-rendering React. */
  onData: (listener: DataListener): (() => void) => {
    dataListeners.add(listener);
    return () => dataListeners.delete(listener);
  },
  onFinish: (listener: (job: LiveJob) => void): (() => void) => {
    finishListeners.add(listener);
    return () => finishListeners.delete(listener);
  },
  get: (): Snapshot => snapshot,
};

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useJobStore(): Snapshot {
  return useSyncExternalStore(subscribe, jobs.get);
}

/** True while any command, or one whose args start with `prefix`, is running. */
export function useBusy(prefix?: readonly string[]): boolean {
  const { jobs: all } = useJobStore();
  return all.some(
    (job) =>
      job.state === "running" &&
      (prefix === undefined || prefix.every((part, index) => job.args[index] === part)),
  );
}
