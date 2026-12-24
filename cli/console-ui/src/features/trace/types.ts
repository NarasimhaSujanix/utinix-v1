// What POST /api/trace really sends (cli/chat_trace.py and cli/console.py), newline-delimited.
// `src/api/types.ts` has a first guess of this; the differences are: the stream's own error
// frame carries `v`, not `message`, and `event` is one of the SSE events of
// contracts/sse/events.schema.json rather than an open record.

export interface TraceItem {
  label: string;
  value: string;
}

export type RefusalType = "not_found" | "not_permitted" | "out_of_scope";

interface Envelope {
  seq: number;
  message_id: string;
  ts: string;
}

export interface CitationEvent extends Envelope {
  type: "citation";
  ref: number;
  document_version_id: string;
  clause_id: string;
  title: string;
  page?: number | null;
  quote: string;
}

export interface CompletedEvent extends Envelope {
  type: "message.completed";
  outcome: "answered" | "partial" | "refused";
  refusal_type?: RefusalType;
  usage?: { input_tokens?: number; output_tokens?: number };
}

/** The twelve event types of the chat stream. Weave emits a subset of them today. */
export type SseEvent =
  | (Envelope & { type: "message.started"; model_alias: string; assistant_id?: string | null })
  | CompletedEvent
  | (Envelope & { type: "message.stopped"; reason: "user" | "timeout" | "kill_switch" })
  | (Envelope & { type: "error"; code: string; retry_after_s?: number })
  | (Envelope & { type: "thinking.delta"; summary: string })
  | (Envelope & { type: "text.delta"; text: string })
  | (Envelope & { type: "block"; block_type: string; block: Record<string, unknown> })
  | CitationEvent
  | (Envelope & { type: "tool.started"; call_id: string; tool: string; label: string })
  | (Envelope & { type: "tool.finished"; call_id: string; status: "ok" | "denied" | "failed" })
  | (Envelope & { type: "research.step"; step: number; label: string })
  | (Envelope & { type: "heartbeat" });

export type TraceFrame =
  | { t: "begin"; id: number; layer: string; title: string; detail: string }
  | {
      t: "end";
      id: number;
      ms: number;
      ok: boolean;
      result: string;
      items: TraceItem[];
      raw: string | null;
    }
  | { t: "event"; event: SseEvent }
  | { t: "error"; v: string };

// ───────────────────────────────────────────────────────────── what the page keeps

export interface StepEnd {
  ms: number;
  ok: boolean;
  result: string;
  items: readonly TraceItem[];
  raw: string | null;
}

/** One begin/end pair. `depth` and `parent` come from the steps open when it began. */
export interface Step {
  id: number;
  layer: string;
  title: string;
  detail: string;
  depth: number;
  parent: number | null;
  beganAt: number; // Date.now() when the begin frame arrived, for the live clock
  end: StepEnd | null;
}

/** The answer as the SSE events build it. */
export interface Answer {
  alias: string | null;
  messageId: string | null;
  text: string;
  thinking: string;
  citations: readonly CitationEvent[];
  blocks: readonly string[]; // block types, in order; blocks are not drawn here
  completed: CompletedEvent | null;
  stopped: "user" | "timeout" | "kill_switch" | null;
  errorCode: string | null;
}

export type TraceStatus = "running" | "done" | "cancelled" | "failed";

/** One earlier turn of the chat, sent with a follow-up so Weave sees the chat so far. */
export interface Turn {
  role: "user" | "assistant";
  text: string;
}

export interface Trace {
  key: number;
  question: string;
  /** The chat before this question: empty for a new chat, else the earlier answered turns. */
  history: readonly Turn[];
  startedAt: number;
  status: TraceStatus;
  /** Why it failed: refused by the console, the stream's error frame, or the network. */
  error: string | null;
  /** Wall-clock time in the browser, from Ask to the last frame. */
  wallMs: number | null;
  steps: readonly Step[]; // in the order they began, which is also the order to draw them
  open: readonly number[]; // ids of the steps still open, outermost first
  answer: Answer;
}
