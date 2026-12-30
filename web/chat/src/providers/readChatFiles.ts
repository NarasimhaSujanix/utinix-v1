import type { ChatFile, ChatFileList } from "services/api/chatFiles";
import type { SendMessageBody } from "services/api/types";

// Attach the composer's uploads to a chat and wait until Lens has read them, so the question
// that follows can quote them (ADR 0035). Pure: the network, the clock and the timer come in.

export interface FileToRead {
  fileId: string;
  name: string;
}

export type FileOutcome =
  | { fileId: string; name: string; state: "ready" }
  | { fileId: string; name: string; state: "failed"; reason: string };

export interface ReadResult {
  /** The server keeps files but does not read them (409 file_reading_off). */
  off: boolean;
  outcomes: FileOutcome[];
}

export interface ReadDeps {
  attach: (chatId: string, fileId: string) => Promise<ChatFile>;
  list: (chatId: string) => Promise<ChatFileList>;
  sleep: (ms: number) => Promise<void>;
  now: () => number;
  /** True once the user stopped or left the chat: stop polling. */
  cancelled?: () => boolean;
  intervalMs?: number;
  timeoutMs?: number;
}

export const POLL_INTERVAL_MS = 2_000;
export const READ_TIMEOUT_MS = 120_000;

const codeOf = (e: unknown): string => {
  const code = (e as { code?: unknown } | null)?.code;
  return typeof code === "string" && code !== "" ? code : "attach_failed";
};

const statusOf = (e: unknown): number => {
  const status = (e as { status?: unknown } | null)?.status;
  return typeof status === "number" ? status : 0;
};

export const attachAndWait = async (
  chatId: string,
  files: FileToRead[],
  deps: ReadDeps,
  onReading?: (names: string[]) => void,
): Promise<ReadResult> => {
  const outcomes: FileOutcome[] = [];
  // Attachment id -> the file it reads.
  const pending = new Map<string, FileToRead>();
  for (const f of files) {
    try {
      const row = await deps.attach(chatId, f.fileId);
      if (row.status === "ready") outcomes.push({ ...f, state: "ready" });
      else pending.set(row.id, f);
    } catch (e: unknown) {
      const code = codeOf(e);
      if (code === "file_reading_off") return { off: true, outcomes: [] };
      outcomes.push({ ...f, state: "failed", reason: code });
    }
  }
  if (pending.size === 0) return { off: false, outcomes };
  onReading?.([...pending.values()].map((f) => f.name));

  const deadline = deps.now() + (deps.timeoutMs ?? READ_TIMEOUT_MS);
  const giveUp = (reason: string): void => {
    for (const f of pending.values()) outcomes.push({ ...f, state: "failed", reason });
    pending.clear();
  };
  while (pending.size > 0) {
    await deps.sleep(deps.intervalMs ?? POLL_INTERVAL_MS);
    if (deps.cancelled?.() === true) {
      giveUp("cancelled");
      break;
    }
    let listed: ChatFileList;
    try {
      listed = await deps.list(chatId);
    } catch (e: unknown) {
      // A refusal will not change by asking again; a dropped connection may.
      const status = statusOf(e);
      if (status >= 400 && status < 500 && status !== 429) {
        giveUp(codeOf(e));
        break;
      }
      if (deps.now() >= deadline) giveUp("timeout");
      continue;
    }
    for (const row of listed.items) {
      const f = pending.get(row.id);
      if (!f) continue;
      if (row.status === "ready") {
        outcomes.push({ ...f, state: "ready" });
        pending.delete(row.id);
      } else if (row.status === "failed" || row.status === "quarantined") {
        outcomes.push({ ...f, state: "failed", reason: row.error ?? row.status });
        pending.delete(row.id);
      }
    }
    if (pending.size > 0 && deps.now() >= deadline) giveUp("timeout");
  }
  return { off: false, outcomes };
};

const REASONS: Record<string, string> = {
  file_blocked: "the virus scan blocked it",
  quarantined: "the virus scan blocked it",
  unsupported_type: "only PDF, Word and text files can be read",
  file_too_large: "it is larger than 20 MB",
  chat_files_full: "this chat already holds 50 MB of files",
  file_not_found: "the upload could not be found",
  timeout: "reading it took too long",
};

/** Why a file could not be read, in words for the user. */
export const reasonText = (code: string): string => REASONS[code] ?? "it could not be read";

/** What the thread says about the files once waiting is over; null when every file was read. */
export const resultNotice = (result: ReadResult): string | null => {
  if (result.off) return "This server keeps files but doesn't read them yet. Answering without them.";
  const failed = result.outcomes.filter(
    (o): o is Extract<FileOutcome, { state: "failed" }> => o.state === "failed" && o.reason !== "cancelled",
  );
  if (failed.length === 0) return null;
  const lines = failed.map((o) => `${o.name}: ${reasonText(o.reason)}`);
  return `Couldn't read ${lines.join("; ")}. Answering without ${failed.length === 1 ? "it" : "them"}.`;
};

/** The thread's line about the chat's files: `busy` while they are being read. */
export interface FileNotice {
  busy: boolean;
  text: string;
}

export const readingNotice = (names: string[]): FileNotice => ({
  busy: true,
  text: `Reading your ${names.length === 1 ? "file" : "files"} (${names.join(", ")})… This can take up to a minute.`,
});

/** The body to stream: the uploads were attached to the chat, so they never go in the message. */
export const withoutFiles = (body: SendMessageBody): SendMessageBody => {
  const copy = { ...body };
  delete copy.files;
  return copy;
};

export interface SendDeps extends ReadDeps {
  stream: (chatId: string, body: SendMessageBody) => void;
  notice: (n: FileNotice | null) => void;
  /** False once the user stopped or opened another chat: then nothing is sent. */
  stillHere: () => boolean;
  warn?: (msg: string, e: unknown) => void;
}

/**
 * Attach the body's files to the chat, wait until they are read (or refused, or too slow), then
 * ask. A file that cannot be read is named with its reason and the question is still sent.
 */
export const sendAfterReading = async (chatId: string, body: SendMessageBody, deps: SendDeps): Promise<void> => {
  const files = (body.files ?? []).map((f) => ({ fileId: f.fileId, name: f.name }));
  if (files.length > 0) {
    deps.notice(readingNotice(files.map((f) => f.name)));
    let result: ReadResult;
    try {
      result = await attachAndWait(chatId, files, { ...deps, cancelled: () => !deps.stillHere() }, (names) => {
        if (deps.stillHere()) deps.notice(readingNotice(names));
      });
    } catch (e: unknown) {
      deps.warn?.("reading chat files failed", e);
      result = { off: false, outcomes: files.map((f) => ({ ...f, state: "failed", reason: "attach_failed" })) };
    }
    if (!deps.stillHere()) return;
    const text = resultNotice(result);
    deps.notice(text === null ? null : { busy: false, text });
  }
  deps.stream(chatId, withoutFiles(body));
};
