import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  type ReactNode,
} from "react";
import { mutate } from "swr";
import { log } from "lib/log";
import { richAnswers } from "config";
import {
  approveAction as apiApproveAction,
  cancelAction as apiCancelAction,
  chatsApi,
  editUserMessage as apiEditUserMessage,
  sendMessage as apiSendMessage,
  stopMessage as apiStopMessage,
  submitFeedback as apiSubmitFeedback,
  type SendMessageHandle,
} from "services/api/chats";
import { uploadFile } from "services/api/uploads";
import { attachFile, listChatFiles } from "services/api/chatFiles";
import { sendAfterReading, type FileNotice } from "./readChatFiles";
import type { SseEnvelope } from "services/sse/consume";
import type { Message } from "components/blocks/types";
import type { FileRef, MessageOutcome, SendMessageBody, Source, ToolCall } from "services/api/types";

type Block = NonNullable<Message["blocks"]>[number];

export interface Attachment {
  fileId: string;
  name: string;
  size: number;
  type: string;
  uploading?: boolean;
}

interface ChatState {
  chatId: string | null;
  /** True once the messages for `chatId` have been applied (loaded or freshly created). */
  ready: boolean;
  messages: Message[];
  streamingMessageId: string | null;
  draftText: string;
  modelId: string;
  styleId: string;
  assistantId: string | null;
  connectors: string[];
  research: boolean;
  openSourceId: string | null;
  openArtifactId: string | null;
  feedbackMessageId: string | null;
  openFeedback: { mid: string; thumb: "up" | "down" } | null;
  sources: Record<string, Source>;
  /** Citation ref number -> source id. */
  citationRefs: Record<number, string>;
  attachments: Attachment[];
  /** What the thread says about the files of the last question (being read, or not readable). */
  fileNotice: FileNotice | null;
  lastSeq: number;
  error: { code: string; retryAfterS?: number } | null;
}

const initial: ChatState = {
  chatId: null,
  ready: false,
  messages: [],
  streamingMessageId: null,
  draftText: "",
  modelId: "reason",
  styleId: "normal",
  assistantId: null,
  connectors: [],
  research: false,
  openSourceId: null,
  openArtifactId: null,
  feedbackMessageId: null,
  openFeedback: null,
  sources: {},
  citationRefs: {},
  attachments: [],
  fileNotice: null,
  lastSeq: 0,
  error: null,
};

type Action =
  | {
      type: "openChat";
      chatId: string;
      messages: Message[];
      citations: Record<number, string>;
      sources?: Record<string, Source>;
      ready: boolean;
    }
  | { type: "closeChat" }
  | { type: "setDraft"; text: string }
  | { type: "addMessage"; message: Message }
  | { type: "resendStarted"; userId: string; text: string; message: Message }
  | { type: "patchMessage"; id: string; patch: Partial<Message> }
  | { type: "editText"; id: string; text: string }
  | { type: "appendText"; id: string; delta: string }
  | { type: "appendThinking"; id: string; delta: string }
  | { type: "addBlock"; id: string; block: Block }
  | { type: "patchBlock"; id: string; index: number; patch: Record<string, unknown> }
  | { type: "addToolCall"; id: string; tool: ToolCall }
  | { type: "patchToolCall"; id: string; callId: string; patch: Partial<ToolCall> }
  | { type: "researchStep"; id: string; step: number; label: string }
  | { type: "addCitation"; ref: number; source: Source }
  | { type: "complete"; id: string; outcome: MessageOutcome; refusalType?: Message["refusalType"] }
  | { type: "stop"; id: string }
  | { type: "fail"; code: string; retryAfterS?: number }
  | { type: "clearError" }
  | { type: "setModel"; id: string }
  | { type: "setStyle"; id: string }
  | { type: "setAssistant"; id: string | null }
  | { type: "toggleConnector"; id: string }
  | { type: "toggleResearch" }
  | { type: "openSource"; id: string }
  | { type: "closeSource" }
  | { type: "openArtifact"; id: string }
  | { type: "closeArtifact" }
  | { type: "openFeedback"; id: string; thumb?: "up" | "down" }
  | { type: "closeFeedback" }
  | { type: "addAttachment"; attachment: Attachment }
  | { type: "replaceAttachment"; tmpId: string; attachment: Attachment }
  | { type: "removeAttachment"; fileId: string }
  | { type: "clearAttachments" }
  | { type: "setFileNotice"; notice: FileNotice | null }
  | { type: "setSeq"; seq: number };

const mapMsg = (state: ChatState, id: string, fn: (m: Message) => Message): ChatState => ({
  ...state,
  messages: state.messages.map((m) => (m.id === id ? fn(m) : m)),
});

/** After the user stops a message, only its message.stopped may still change it. */
export const ignoredAfterStop = (mid: string, stopped: string | null, type: string): boolean =>
  mid !== "" && mid === stopped && type !== "message.stopped";

/**
 * Ask the server to stop, then close the stream. Aborting first closes the stream, the
 * server drops the run, and the stop POST answers 404 with no message.stopped (#261).
 */
export const stopThenAbort = (
  stop: () => Promise<unknown>,
  abort: () => void,
  onError: (e: unknown) => void,
): Promise<void> =>
  stop()
    .then(() => undefined)
    .catch(onError)
    .finally(abort);

/** A retry or edit waiting for its stream: the prompt to resend and the text to send. */
export interface Resend {
  userId: string;
  text: string;
  files?: FileRef[];
}

/**
 * What to resend for a retry or edit of message `id`: a user message is resent itself, an
 * assistant message by the prompt before it. Nothing is removed here (#377).
 */
export const planResend = (messages: Message[], id: string, overrideText?: string): Resend | null => {
  let idx = messages.findIndex((m) => m.id === id);
  if (idx < 0) return null;
  while (idx >= 0 && messages[idx]?.role !== "user") idx -= 1;
  const user = messages[idx];
  if (!user) return null;
  const text = overrideText ?? user.text ?? "";
  if (!text.trim()) return null;
  return { userId: user.id, text, ...(user.files && user.files.length > 0 && { files: user.files }) };
};

/** Resend through one stream request; nothing else goes to the server (#377). */
export const resendVia = (
  messages: Message[],
  id: string,
  stream: (plan: Resend) => void,
  overrideText?: string,
): boolean => {
  const plan = planResend(messages, id, overrideText);
  if (plan) stream(plan);
  return plan !== null;
};

/** The message the error banner retries: the last one, so a failed prompt retries itself. */
export const retryLastId = (messages: Message[]): string | null => messages.at(-1)?.id ?? null;

const reducer = (state: ChatState, a: Action): ChatState => {
  switch (a.type) {
    case "openChat":
      return {
        ...initial,
        modelId: state.modelId,
        styleId: state.styleId,
        assistantId: state.assistantId,
        connectors: state.connectors,
        research: state.research,
        chatId: a.chatId,
        ready: a.ready,
        messages: a.messages,
        citationRefs: a.citations,
        sources: a.sources ?? {},
      };
    case "closeChat":
      return { ...initial };
    case "setDraft":
      return { ...state, draftText: a.text };
    case "addMessage":
      return {
        ...state,
        error: null,
        messages: [...state.messages, a.message],
        streamingMessageId:
          a.message.role === "assistant" && a.message.streaming ? a.message.id : state.streamingMessageId,
      };
    case "resendStarted": {
      // Only now, with the new answer streaming, do the turns after the prompt go (#377).
      const idx = state.messages.findIndex((m) => m.id === a.userId);
      const kept =
        idx < 0
          ? state.messages
          : state.messages.slice(0, idx + 1).map((m) => (m.id === a.userId ? { ...m, text: a.text } : m));
      return reducer({ ...state, messages: kept }, { type: "addMessage", message: a.message });
    }
    case "patchMessage":
      return mapMsg(state, a.id, (m) => ({ ...m, ...a.patch }));
    case "editText":
      return mapMsg(state, a.id, (m) => ({ ...m, text: a.text }));
    case "appendText":
      return mapMsg(state, a.id, (m) => ({ ...m, text: (m.text ?? "") + a.delta }));
    case "appendThinking":
      return mapMsg(state, a.id, (m) => ({ ...m, thinkingSummary: (m.thinkingSummary ?? "") + a.delta }));
    case "addBlock":
      return mapMsg(state, a.id, (m) => ({ ...m, blocks: [...(m.blocks ?? []), a.block] }));
    case "patchBlock":
      return mapMsg(state, a.id, (m) => ({
        ...m,
        blocks: (m.blocks ?? []).map((b, i) => (i === a.index ? ({ ...b, ...a.patch }) : b)),
      }));
    case "addToolCall":
      return mapMsg(state, a.id, (m) => ({ ...m, toolCalls: [...(m.toolCalls ?? []), a.tool] }));
    case "patchToolCall":
      return mapMsg(state, a.id, (m) => ({
        ...m,
        toolCalls: (m.toolCalls ?? []).map((t) => (t.callId === a.callId ? { ...t, ...a.patch } : t)),
      }));
    case "researchStep":
      return mapMsg(state, a.id, (m) => {
        const prev = m.research_ ?? { steps: [], done: false };
        return {
          ...m,
          research_: {
            ...prev,
            steps: [...prev.steps, { step: String(a.step), label: a.label }],
            sourcesSeen: (prev.sourcesSeen ?? 0) + 3,
            kept: (prev.kept ?? 0) + 1,
            minutes: Math.max(1, Math.round((prev.steps.length + 1) * 0.7)),
          },
        };
      });
    case "addCitation":
      return {
        ...state,
        sources: { ...state.sources, [a.source.id]: a.source },
        citationRefs: { ...state.citationRefs, [a.ref]: a.source.id },
      };
    case "complete":
      return {
        ...mapMsg(state, a.id, (m) => ({
          ...m,
          streaming: false,
          outcome: a.outcome,
          ...(a.refusalType !== undefined && { refusalType: a.refusalType }),
          ...(m.research_ !== undefined && { research_: { ...m.research_, done: true } }),
        })),
        streamingMessageId: null,
      };
    case "stop":
      return {
        ...mapMsg(state, a.id, (m) => ({ ...m, streaming: false, outcome: "stopped" })),
        streamingMessageId: null,
      };
    case "fail":
      return {
        ...state,
        streamingMessageId: null,
        messages: state.messages.map((m) => (m.streaming ? { ...m, streaming: false, outcome: "partial" } : m)),
        error: { code: a.code, ...(a.retryAfterS !== undefined && { retryAfterS: a.retryAfterS }) },
      };
    case "clearError":
      return { ...state, error: null };
    case "setModel":
      return { ...state, modelId: a.id };
    case "setStyle":
      return { ...state, styleId: a.id };
    case "setAssistant":
      return { ...state, assistantId: a.id };
    case "toggleConnector":
      return {
        ...state,
        connectors: state.connectors.includes(a.id)
          ? state.connectors.filter((x) => x !== a.id)
          : [...state.connectors, a.id],
      };
    case "toggleResearch":
      return { ...state, research: !state.research };
    case "openSource":
      return { ...state, openSourceId: a.id };
    case "closeSource":
      return { ...state, openSourceId: null };
    case "openArtifact":
      return { ...state, openArtifactId: a.id };
    case "closeArtifact":
      return { ...state, openArtifactId: null };
    case "openFeedback":
      return { ...state, feedbackMessageId: a.id, openFeedback: { mid: a.id, thumb: a.thumb ?? "down" } };
    case "closeFeedback":
      return { ...state, feedbackMessageId: null, openFeedback: null };
    case "addAttachment":
      return { ...state, attachments: [...state.attachments, a.attachment] };
    case "replaceAttachment":
      return {
        ...state,
        attachments: state.attachments.map((f) => (f.fileId === a.tmpId ? a.attachment : f)),
      };
    case "removeAttachment":
      return { ...state, attachments: state.attachments.filter((f) => f.fileId !== a.fileId) };
    case "clearAttachments":
      return { ...state, attachments: [] };
    case "setFileNotice":
      return { ...state, fileNotice: a.notice };
    case "setSeq":
      return { ...state, lastSeq: a.seq };
  }
};

interface LoadedChat {
  messages?: Message[];
  citations?: Record<number, string>;
  // The cited sources by id (GET /api/v1/chats/{id}), so a reopened chat shows the same quotes.
  sources?: Record<string, Source>;
}

interface ChatCtx extends ChatState {
  openChat: (id: string, messages: Message[]) => void;
  closeChat: () => void;
  setDraft: (t: string) => void;
  setModel: (id: string) => void;
  setStyle: (id: string) => void;
  setAssistant: (id: string | null) => void;
  toggleConnector: (id: string) => void;
  toggleResearch: () => void;
  sendMessage: (body: string | SendMessageBody) => void;
  stopMessage: () => void;
  retryMessage: (mid: string) => void;
  openSource: (id: string) => void;
  closeSource: () => void;
  openArtifact: (id: string) => void;
  closeArtifact: () => void;
  closeFeedback: () => void;
  appendSSEEvent: (evt: SseEnvelope) => void;
  approveAction: (messageId: string, index: number) => void;
  cancelAction: (messageId: string, index: number) => void;
  isStreaming: boolean;
  removeAttachment: (fileId: string) => void;
  attachLocalFiles: (files: FileList | File[]) => void;
  openFeedbackModal: (mid: string, thumb: "up" | "down") => void;
  closeFeedbackModal: () => void;
  submitFeedback: (
    mid: string,
    payload: { thumb: "up" | "down"; note?: string; reasons?: string[] },
  ) => Promise<void>;
  editMessage: (mid: string, text: string) => void;
  loadChat: (id: string, chat?: unknown) => void;
  startNewChat: (prompt: string) => Promise<string | null>;
  dismissError: () => void;
  dismissFileNotice: () => void;
  citationsById: Record<string, Source>;
}

const Ctx = createContext<ChatCtx | null>(null);

const str = (v: unknown, fallback = ""): string => (typeof v === "string" ? v : fallback);

const isAbort = (e: unknown): boolean => e instanceof DOMException && e.name === "AbortError";

const REFUSALS = new Set(["not_found", "not_permitted", "out_of_scope"]);

const ChatProvider = ({ children }: { children: ReactNode }): JSX.Element => {
  const [state, dispatch] = useReducer(reducer, initial);
  const stateRef = useRef<ChatState>(state);
  const handleRef = useRef<SendMessageHandle | null>(null);
  // Set the moment a terminal event arrives. stateRef lags until React renders, so a stream that
  // closes right after message.completed would otherwise read as incomplete.
  const endedRef = useRef(false);
  // The message the user stopped: its stream stays open until the stop POST answers, and
  // anything else it sends in that window must not undo the stop.
  const stoppedRef = useRef<string | null>(null);
  const tmpCounter = useRef(0);
  // The retry or edit the current stream answers; applied on its message.started (#377).
  const resendRef = useRef<Resend | null>(null);
  // The question waiting for its files to be read; aborted by Stop or by opening another chat.
  const waitRef = useRef<AbortController | null>(null);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  const appendSSEEvent = useCallback((evt: SseEnvelope) => {
    const d = (evt.data ?? {}) as Record<string, unknown>;
    const seq = typeof d.seq === "number" ? d.seq : undefined;
    if (seq !== undefined) dispatch({ type: "setSeq", seq });
    const mid = typeof d.message_id === "string" ? d.message_id : "";
    if (ignoredAfterStop(mid, stoppedRef.current, evt.type)) return;
    if (evt.type === "message.completed" || evt.type === "message.stopped" || evt.type === "error") {
      endedRef.current = true;
    }
    switch (evt.type) {
      case "message.started": {
        const message: Message = {
          id: mid,
          role: "assistant",
          createdAt: typeof d.ts === "string" ? d.ts : new Date().toISOString(),
          text: "",
          blocks: [],
          streaming: true,
          ...(typeof d.model_alias === "string" && { modelId: d.model_alias }),
          ...(typeof d.assistant_id === "string" && { assistantId: d.assistant_id }),
        };
        const resend = resendRef.current;
        resendRef.current = null;
        dispatch(
          resend
            ? { type: "resendStarted", userId: resend.userId, text: resend.text, message }
            : { type: "addMessage", message },
        );
        break;
      }
      case "text.delta":
        dispatch({ type: "appendText", id: mid, delta: typeof d.text === "string" ? d.text : "" });
        break;
      case "thinking.delta":
        dispatch({ type: "appendThinking", id: mid, delta: typeof d.summary === "string" ? d.summary : "" });
        break;
      case "block": {
        const raw = d.block as Record<string, unknown> | undefined;
        if (!raw) break;
        const type = typeof d.block_type === "string" ? d.block_type : str(raw.type, "unknown");
        if (!richAnswers && type !== "notice") break;
        dispatch({ type: "addBlock", id: mid, block: { ...raw, type } as unknown as Block });
        break;
      }
      case "tool.started":
        dispatch({
          type: "addToolCall",
          id: mid,
          tool: { callId: String(d.call_id), tool: String(d.tool), label: String(d.label) },
        });
        break;
      case "tool.finished":
        dispatch({
          type: "patchToolCall",
          id: mid,
          callId: String(d.call_id),
          patch: { status: d.status as NonNullable<ToolCall["status"]> },
        });
        break;
      case "citation": {
        const ref = Number(d.ref);
        // Keyed by message and ref: several citations can share a document version, and every
        // answer numbers its own from [1]; otherwise [1] would open another answer's quote.
        const sourceId = `${mid}#${String(d.ref)}`;
        const source: Source = {
          id: sourceId,
          title: str(d.title, sourceId),
          // A quote from a file the user attached is shown as theirs, never as the utility's
          // document (ADR 0035, I-4).
          kind: d.source === "user_file" ? "pdf-attached" : "knowledge-article",
          via: str(d.clause_id),
          excerpt: str(d.quote),
          accessOk: true,
          retrievedAt: new Date().toISOString(),
        };
        dispatch({ type: "addCitation", ref, source });
        break;
      }
      case "research.step":
        dispatch({ type: "researchStep", id: mid, step: Number(d.step), label: str(d.label) });
        break;
      case "message.completed": {
        const rt = typeof d.refusal_type === "string" && REFUSALS.has(d.refusal_type) ? d.refusal_type : undefined;
        dispatch({
          type: "complete",
          id: mid,
          outcome: d.outcome as MessageOutcome,
          ...(rt !== undefined && { refusalType: rt as Message["refusalType"] }),
        });
        break;
      }
      case "message.stopped":
        dispatch({ type: "stop", id: mid });
        break;
      case "error":
        dispatch({
          type: "fail",
          code: str(d.code, "unknown"),
          ...(typeof d.retry_after_s === "number" && { retryAfterS: d.retry_after_s }),
        });
        break;
      default:
        break;
    }
  }, []);

  const runStream = useCallback(
    (chatId: string, body: SendMessageBody, resend: Resend | null = null) => {
      handleRef.current?.abort();
      endedRef.current = false;
      resendRef.current = resend;
      const handle = apiSendMessage(chatId, body, appendSSEEvent);
      handleRef.current = handle;
      handle.wait.then(
        () => {
          // The stream closed cleanly but no terminal event arrived: do not stay on "Stop".
          if (handleRef.current === handle && !endedRef.current) {
            dispatch({ type: "fail", code: "stream_incomplete" });
          }
        },
        (e: unknown) => {
          if (isAbort(e) || handleRef.current !== handle) return;
          log.warn("stream failed", e);
          dispatch({ type: "fail", code: "stream_failed" });
        },
      );
    },
    [appendSSEEvent],
  );

  const buildBody = useCallback((text: string, files?: FileRef[]): SendMessageBody => {
    const s = stateRef.current;
    return {
      text,
      modelId: s.modelId,
      styleId: s.styleId,
      ...(s.research && { research: true }),
      ...(s.assistantId !== null && { assistantId: s.assistantId }),
      ...(s.connectors.length > 0 && { connectors: s.connectors }),
      ...(files && files.length > 0 && { files }),
    };
  }, []);

  const attachmentFiles = (): FileRef[] =>
    stateRef.current.attachments
      .filter((a) => a.uploading !== true)
      .map((a) => ({ fileId: a.fileId, name: a.name, size: a.size, kind: a.type }));

  const sendInto = useCallback(
    (chatId: string, input: string | SendMessageBody) => {
      const body: SendMessageBody =
        typeof input === "string" ? buildBody(input, attachmentFiles()) : input;
      if (!body.text.trim()) return;
      const userMessage: Message = {
        id: `local-${String(Date.now())}-${String(tmpCounter.current++)}`,
        role: "user",
        createdAt: new Date().toISOString(),
        text: body.text,
        ...(body.files && body.files.length > 0 && { files: body.files }),
      };
      dispatch({ type: "addMessage", message: userMessage });
      dispatch({ type: "setDraft", text: "" });
      dispatch({ type: "clearAttachments" });
      dispatch({ type: "setFileNotice", notice: null });
      waitRef.current?.abort();
      const wait = new AbortController();
      waitRef.current = wait;
      const stillHere = (): boolean => !wait.signal.aborted && stateRef.current.chatId === chatId;
      // The uploads are attached to the chat and read by Lens first, so the answer can quote
      // them; the message itself carries only the question (ADR 0035).
      void sendAfterReading(chatId, body, {
        attach: attachFile,
        list: listChatFiles,
        sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
        now: () => Date.now(),
        stillHere,
        notice: (notice) => {
          dispatch({ type: "setFileNotice", notice });
        },
        stream: (id, b) => {
          if (waitRef.current === wait) waitRef.current = null;
          runStream(id, b);
        },
        warn: (msg, e) => {
          log.warn(msg, e);
        },
      });
    },
    [buildBody, runStream],
  );

  const sendMessage = useCallback(
    (input: string | SendMessageBody) => {
      const chatId = stateRef.current.chatId;
      if (!chatId) {
        log.warn("sendMessage: no chat open");
        return;
      }
      sendInto(chatId, input);
    },
    [sendInto],
  );

  const stopMessage = useCallback(() => {
    const id = stateRef.current.streamingMessageId;
    const handle = handleRef.current;
    if (!id) {
      handle?.abort();
      if (waitRef.current) {
        // Still reading the files: the question is not sent.
        waitRef.current.abort();
        waitRef.current = null;
        dispatch({ type: "setFileNotice", notice: null });
      }
      return;
    }
    stoppedRef.current = id;
    dispatch({ type: "stop", id });
    void stopThenAbort(
      () => apiStopMessage(id),
      () => handle?.abort(),
      (e) => {
        log.warn("stop failed", e);
      },
    );
  }, []);

  // Re-asks through POST /chats/{id}/messages, the one route that streams an answer; the
  // backend serves no :retry. The chat keeps every turn until the new answer starts (#377).
  const resendFrom = useCallback(
    (assistantOrUserId: string, overrideText?: string) => {
      const s = stateRef.current;
      if (!s.chatId) return;
      const chatId = s.chatId;
      resendVia(
        s.messages,
        assistantOrUserId,
        (plan) => {
          dispatch({ type: "clearError" });
          runStream(chatId, buildBody(plan.text, plan.files), plan);
        },
        overrideText,
      );
    },
    [buildBody, runStream],
  );

  const retryMessage = useCallback(
    (mid: string) => {
      resendFrom(mid);
    },
    [resendFrom],
  );

  const editMessage = useCallback(
    (mid: string, text: string) => {
      if (!text.trim()) return;
      void apiEditUserMessage(mid, text).catch((e: unknown) => {
        log.warn("edit failed", e);
      });
      resendFrom(mid, text);
    },
    [resendFrom],
  );

  const patchActionState = useCallback((messageId: string, index: number, patch: Record<string, unknown>) => {
    dispatch({ type: "patchBlock", id: messageId, index, patch });
  }, []);

  const approveAction = useCallback(
    (messageId: string, index: number) => {
      patchActionState(messageId, index, { state: "busy" });
      apiApproveAction(messageId, index)
        .then((r) => {
          patchActionState(messageId, index, { state: "done", ref: r.ref });
        })
        .catch((e: unknown) => {
          log.warn("approve failed", e);
          patchActionState(messageId, index, { state: "pending" });
        });
    },
    [patchActionState],
  );

  const cancelAction = useCallback(
    (messageId: string, index: number) => {
      patchActionState(messageId, index, { state: "cancelled" });
      void apiCancelAction(messageId, index).catch((e: unknown) => {
        log.warn("cancel failed", e);
      });
    },
    [patchActionState],
  );

  const attachLocalFiles = useCallback((files: FileList | File[]) => {
    const list = Array.from(files);
    list.forEach((file) => {
      tmpCounter.current += 1;
      const tmpId = `tmp-${String(tmpCounter.current)}`;
      dispatch({
        type: "addAttachment",
        attachment: { fileId: tmpId, name: file.name, size: file.size, type: file.type || "file", uploading: true },
      });
      uploadFile(file)
        .then((ref) => {
          dispatch({
            type: "replaceAttachment",
            tmpId,
            attachment: { fileId: ref.fileId, name: ref.name, size: ref.size, type: ref.kind },
          });
        })
        .catch((e: unknown) => {
          log.warn("upload failed", e);
          dispatch({ type: "removeAttachment", fileId: tmpId });
        });
    });
  }, []);

  const submitFeedback = useCallback(
    async (mid: string, payload: { thumb: "up" | "down"; note?: string; reasons?: string[] }): Promise<void> => {
      dispatch({ type: "patchMessage", id: mid, patch: { feedback: payload.thumb } });
      try {
        await apiSubmitFeedback(mid, payload);
      } catch (e: unknown) {
        log.warn("feedback failed", e);
      }
      dispatch({ type: "closeFeedback" });
    },
    [],
  );

  const loadChat = useCallback((id: string, chat?: unknown) => {
    const s = stateRef.current;
    const payload = chat as LoadedChat | undefined;
    if (payload && Array.isArray(payload.messages)) {
      if (s.chatId === id && s.ready) return;
      handleRef.current?.abort();
      waitRef.current?.abort();
      dispatch({
        type: "openChat",
        chatId: id,
        messages: payload.messages,
        citations: payload.citations ?? {},
        sources: payload.sources ?? {},
        ready: true,
      });
      return;
    }
    if (s.chatId !== id) {
      handleRef.current?.abort();
      waitRef.current?.abort();
      dispatch({ type: "openChat", chatId: id, messages: [], citations: {}, ready: false });
    }
  }, []);

  const startNewChat = useCallback(
    async (prompt: string): Promise<string | null> => {
      const text = prompt.trim();
      if (!text) return null;
      const s = stateRef.current;
      try {
        const created = await chatsApi.create({
          prompt: text,
          ...(s.assistantId !== null && { assistantId: s.assistantId }),
          ...(s.connectors.length > 0 && { tools: s.connectors }),
        });
        handleRef.current?.abort();
        dispatch({ type: "openChat", chatId: created.id, messages: [], citations: {}, ready: true });
        // The new chat belongs at the top of the recent-chats list.
        void mutate((key: unknown) => typeof key === "string" && key.startsWith("/chats?"));
        const body = buildBody(text, attachmentFiles());
        sendInto(created.id, body);
        return created.id;
      } catch (e: unknown) {
        log.warn("create chat failed", e);
        return null;
      }
    },
    [buildBody, sendInto],
  );

  const value = useMemo<ChatCtx>(
    () => ({
      ...state,
      openChat: (id, messages) => {
        dispatch({ type: "openChat", chatId: id, messages, citations: {}, ready: true });
      },
      closeChat: () => {
        dispatch({ type: "closeChat" });
      },
      setDraft: (t) => {
        dispatch({ type: "setDraft", text: t });
      },
      setModel: (id) => {
        dispatch({ type: "setModel", id });
      },
      setStyle: (id) => {
        dispatch({ type: "setStyle", id });
      },
      setAssistant: (id) => {
        dispatch({ type: "setAssistant", id });
      },
      toggleConnector: (id) => {
        dispatch({ type: "toggleConnector", id });
      },
      toggleResearch: () => {
        dispatch({ type: "toggleResearch" });
      },
      sendMessage,
      stopMessage,
      retryMessage,
      openSource: (id) => {
        dispatch({ type: "openSource", id });
      },
      closeSource: () => {
        dispatch({ type: "closeSource" });
      },
      openArtifact: (id) => {
        dispatch({ type: "openArtifact", id });
      },
      closeArtifact: () => {
        dispatch({ type: "closeArtifact" });
      },
      closeFeedback: () => {
        dispatch({ type: "closeFeedback" });
      },
      appendSSEEvent,
      approveAction,
      cancelAction,
      // Waiting for the files counts as streaming: Stop cancels the question, Send waits.
      isStreaming: state.streamingMessageId !== null || state.fileNotice?.busy === true,
      removeAttachment: (fileId) => {
        dispatch({ type: "removeAttachment", fileId });
      },
      attachLocalFiles,
      openFeedbackModal: (mid, thumb) => {
        dispatch({ type: "openFeedback", id: mid, thumb });
      },
      closeFeedbackModal: () => {
        dispatch({ type: "closeFeedback" });
      },
      submitFeedback,
      editMessage,
      loadChat,
      startNewChat,
      dismissError: () => {
        dispatch({ type: "clearError" });
      },
      dismissFileNotice: () => {
        dispatch({ type: "setFileNotice", notice: null });
      },
      citationsById: state.sources,
    }),
    [
      state,
      sendMessage,
      stopMessage,
      retryMessage,
      appendSSEEvent,
      approveAction,
      cancelAction,
      attachLocalFiles,
      submitFeedback,
      editMessage,
      loadChat,
      startNewChat,
    ],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
};

export default ChatProvider;

// Exposed for unit tests only.
export { reducer as chatReducer, initial as initialChatState };

export const useChat = (): ChatCtx => {
  const v = useContext(Ctx);
  if (!v) throw new Error("useChat must be used within ChatProvider");
  return v;
};
