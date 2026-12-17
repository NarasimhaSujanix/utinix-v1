// The terminal page's session: its scrollback and its history. It lives outside React so that
// leaving the page and coming back keeps both, and so that a command still running keeps
// collecting its output meanwhile. Nothing is stored in the browser: a reload starts clean.
import { useSyncExternalStore } from "react";
import { jobs, type LiveJob } from "@/lib/jobs";
import { sgr } from "@/ui/XTerm";
import { cancelJob, echoLine, exitLine } from "./jobText";

/** What a terminal is sent: text to append, or null to clear the screen. */
type Sink = (data: string | null) => void;

interface Snapshot {
  running: LiveJob["key"] | null; // the job this terminal is waiting for
  since: number | null; // when that job was started (Date.now())
  history: readonly string[]; // oldest first
}

const LIMIT = 400_000; // characters of scrollback kept for a remount
const INTRO = `${sgr.dim("Type a utinix command. Tab completes, ↑ and ↓ recall, `help` lists every command.")}\n\n`;

let transcript = INTRO;
let lineOpen = false; // the last output did not end its line
let snapshot: Snapshot = { running: null, since: null, history: [] };
const sinks = new Set<Sink>();
const listeners = new Set<() => void>();

function publish(next: Snapshot): void {
  snapshot = next;
  listeners.forEach((listener) => {
    listener();
  });
}

function emit(data: string): void {
  if (data === "") return;
  transcript += data;
  if (transcript.length > LIMIT) {
    const cut = transcript.indexOf("\n", transcript.length - Math.floor(LIMIT * 0.75));
    transcript = cut < 0 ? "" : transcript.slice(cut + 1);
  }
  lineOpen = !data.endsWith("\n");
  sinks.forEach((sink) => {
    sink(data);
  });
}

jobs.onData((key, data) => {
  if (key === snapshot.running) emit(data);
});

export const session = {
  /** Everything printed so far, for a terminal that has just mounted. */
  transcript: (): string => transcript,
  attach: (sink: Sink): (() => void) => {
    sinks.add(sink);
    return () => sinks.delete(sink);
  },
  print: (text: string): void => {
    emit(text.endsWith("\n") ? text : `${text}\n`);
  },
  /** Show the prompt and what was typed after it. */
  echo: (args: readonly string[]): void => {
    emit(echoLine(args));
  },
  remember: (line: string): void => {
    if (snapshot.history.at(-1) === line) return;
    publish({ ...snapshot, history: [...snapshot.history, line].slice(-200) });
  },
  clear: (): void => {
    transcript = "";
    lineOpen = false;
    sinks.forEach((sink) => {
      sink(null);
    });
  },
  /** Run `utinix <args>` and stream it into the scrollback. One command at a time. */
  run: async (args: string[]): Promise<void> => {
    if (snapshot.running !== null) return;
    // The store opens the dock for every job; here the output is already on screen.
    const dockWasOpen = jobs.get().dockOpen;
    const finished = jobs.run(args);
    if (!dockWasOpen) jobs.setDock(false);
    publish({ ...snapshot, running: jobs.get().activeKey, since: Date.now() });
    const job = await finished;
    if (lineOpen) emit("\n");
    emit(`${exitLine(job)}\n`);
    publish({ ...snapshot, running: null, since: null });
  },
  cancel: async (): Promise<void> => {
    const job = jobs.get().jobs.find((entry) => entry.key === snapshot.running);
    if (!job) return;
    const problem = await cancelJob(job);
    if (problem !== null) {
      if (lineOpen) emit("\n");
      emit(`${sgr.down(`Could not cancel: ${problem}`)}\n`);
    }
  },
  get: (): Snapshot => snapshot,
};

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSession(): Snapshot {
  return useSyncExternalStore(subscribe, session.get);
}
