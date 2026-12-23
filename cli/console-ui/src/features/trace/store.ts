// The last five traces, in memory only: nothing about a question is kept in the browser's
// storage. The stream runs outside React, so a trace keeps arriving while another page is open.
import { useSyncExternalStore } from "react";
import { streamJson } from "@/api/client";
import type { Answer, SseEvent, Step, Trace, TraceFrame, Turn } from "./types";

const KEEP = 5;
export const MAX_QUESTION = 4000; // the console refuses longer questions
const MAX_TURNS = 20; // the console's limit, and ChatServices.history_limit
const MAX_TURN_TEXT = 16_000;

/** The chat so far after `trace`, for a follow-up; null when it was not answered. The chat API
 * keeps only answered exchanges, so a refused or failed trace cannot be followed up. */
export function followUpTurns(trace: Trace): readonly Turn[] | null {
  const answer = trace.answer.text.trim();
  if (trace.status !== "done" || trace.answer.completed?.outcome !== "answered" || answer === "") {
    return null;
  }
  const turns: Turn[] = [
    ...trace.history,
    { role: "user", text: trace.question },
    { role: "assistant", text: answer.slice(0, MAX_TURN_TEXT) },
  ];
  return turns.slice(-MAX_TURNS);
}

interface Snapshot {
  traces: readonly Trace[]; // newest first
  selected: number | null;
}

let snapshot: Snapshot = { traces: [], selected: null };
let nextKey = 1;
let controller: AbortController | null = null;
const listeners = new Set<() => void>();

function publish(next: Snapshot): void {
  snapshot = next;
  listeners.forEach((listener) => {
    listener();
  });
}

function patch(key: number, change: (trace: Trace) => Trace): void {
  publish({
    ...snapshot,
    traces: snapshot.traces.map((trace) => (trace.key === key ? change(trace) : trace)),
  });
}

const EMPTY_ANSWER: Answer = {
  alias: null,
  messageId: null,
  text: "",
  thinking: "",
  citations: [],
  blocks: [],
  completed: null,
  stopped: null,
  errorCode: null,
};

function withEvent(answer: Answer, event: SseEvent): Answer {
  switch (event.type) {
    case "message.started":
      return { ...answer, alias: event.model_alias, messageId: event.message_id };
    case "text.delta":
      return { ...answer, text: answer.text + event.text };
    case "thinking.delta":
      return { ...answer, thinking: answer.thinking + event.summary };
    case "citation":
      return { ...answer, citations: [...answer.citations, event] };
    case "block":
      return { ...answer, blocks: [...answer.blocks, event.block_type] };
    case "message.completed":
      return { ...answer, completed: event };
    case "message.stopped":
      return { ...answer, stopped: event.reason };
    case "error":
      return { ...answer, errorCode: event.code };
    case "tool.started":
    case "tool.finished":
    case "research.step":
    case "heartbeat":
      return answer;
  }
}

/** Fold one frame into a trace. A begin inside another open step is that step's child. */
export function apply(trace: Trace, frame: TraceFrame, now: number): Trace {
  switch (frame.t) {
    case "begin": {
      const step: Step = {
        id: frame.id,
        layer: frame.layer,
        title: frame.title,
        detail: frame.detail,
        depth: trace.open.length,
        parent: trace.open.at(-1) ?? null,
        beganAt: now,
        end: null,
      };
      return { ...trace, steps: [...trace.steps, step], open: [...trace.open, frame.id] };
    }
    case "end":
      return {
        ...trace,
        open: trace.open.filter((id) => id !== frame.id),
        steps: trace.steps.map((step) =>
          step.id === frame.id
            ? {
                ...step,
                end: {
                  ms: frame.ms,
                  ok: frame.ok,
                  result: frame.result,
                  items: frame.items,
                  raw: frame.raw,
                },
              }
            : step,
        ),
      };
    case "event":
      return { ...trace, answer: withEvent(trace.answer, frame.event) };
    case "error":
      return { ...trace, error: frame.v };
  }
}

async function run(
  key: number,
  question: string,
  history: readonly Turn[],
  signal: AbortSignal,
): Promise<void> {
  const started = performance.now();
  try {
    await streamJson<TraceFrame>(
      "/api/trace",
      { question, history },
      (frame) => {
        patch(key, (trace) => apply(trace, frame, Date.now()));
      },
      signal,
    );
    patch(key, (trace) => {
      const finished = trace.answer.completed !== null || trace.answer.stopped !== null;
      const error =
        trace.error ??
        (trace.answer.errorCode !== null
          ? `The answer path reported ${trace.answer.errorCode}.`
          : finished
            ? null
            : "The stream ended before the answer was complete.");
      return {
        ...trace,
        status: error === null ? "done" : "failed",
        error,
        wallMs: performance.now() - started,
      };
    });
  } catch (error) {
    const cancelled = signal.aborted;
    const message = error instanceof Error ? error.message : String(error);
    patch(key, (trace) => ({
      ...trace,
      status: cancelled ? "cancelled" : "failed",
      error: cancelled ? null : message,
      wallMs: performance.now() - started,
    }));
  } finally {
    if (controller?.signal === signal) controller = null;
  }
}

export const traces = {
  /** Ask one question; with `after`, as a follow-up to that trace's chat. A trace that is
   * still running is cancelled first: one at a time. */
  ask: (question: string, after?: Trace): void => {
    const text = question.trim();
    if (text === "" || text.length > MAX_QUESTION) return;
    const history = (after && followUpTurns(after)) ?? [];
    controller?.abort();
    const next = new AbortController();
    controller = next;
    const key = nextKey++;
    const trace: Trace = {
      key,
      question: text,
      history,
      startedAt: Date.now(),
      status: "running",
      error: null,
      wallMs: null,
      steps: [],
      open: [],
      answer: EMPTY_ANSWER,
    };
    publish({ traces: [trace, ...snapshot.traces].slice(0, KEEP), selected: key });
    void run(key, text, history, next.signal);
  },
  cancel: (): void => {
    controller?.abort();
  },
  select: (key: number): void => {
    publish({ ...snapshot, selected: key });
  },
  get: (): Snapshot => snapshot,
};

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useTraces(): Snapshot {
  return useSyncExternalStore(subscribe, traces.get);
}
