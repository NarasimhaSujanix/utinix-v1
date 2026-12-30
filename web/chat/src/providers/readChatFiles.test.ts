import { describe, expect, it, vi } from "vitest";
import { messageBody } from "services/api/chats";
import type { ChatFile, ChatFileList } from "services/api/chatFiles";
import type { SendMessageBody } from "services/api/types";
import {
  attachAndWait,
  resultNotice,
  sendAfterReading,
  type FileNotice,
  type ReadDeps,
  type SendDeps,
} from "./readChatFiles";

const CHAT = "chat-1";

const refusal = (status: number, code: string): Error => Object.assign(new Error(code), { status, code });

const row = (id: string, fileId: string, status: ChatFile["status"], error: string | null = null): ChatFile => ({
  id,
  fileId,
  name: `${fileId}.pdf`,
  kind: "pdf",
  size: 10,
  status,
  chunks: status === "ready" ? 2 : null,
  error,
});

/** A clock that moves only when the poller sleeps, and a server whose answers are scripted. */
const fakeDeps = (
  attach: ReadDeps["attach"],
  lists: ChatFileList[],
): ReadDeps & { list: ReturnType<typeof vi.fn<ReadDeps["list"]>> } => {
  let t = 0;
  let i = 0;
  return {
    attach,
    list: vi.fn<ReadDeps["list"]>(() => {
      const answer = lists[Math.min(i, lists.length - 1)] ?? { items: [], flow: "lens" };
      i += 1;
      return Promise.resolve(answer);
    }),
    sleep: (ms) => {
      t += ms;
      return Promise.resolve();
    },
    now: () => t,
  };
};

const body = (files: SendMessageBody["files"]): SendMessageBody => ({
  text: "What does clause 4 of my file say?",
  modelId: "reason",
  ...(files && { files }),
});

const sendDeps = (read: ReadDeps): SendDeps & { notices: (FileNotice | null)[]; sent: SendMessageBody[] } => {
  const notices: (FileNotice | null)[] = [];
  const sent: SendMessageBody[] = [];
  return {
    ...read,
    notices,
    sent,
    notice: (n) => notices.push(n),
    stream: (_id, b) => sent.push(b),
    stillHere: () => true,
  };
};

describe("attachAndWait (ADR 0035)", () => {
  it("attaches every upload by its fileId and waits until each is ready", async () => {
    const attach = vi.fn<ReadDeps["attach"]>((_c, fileId) =>
      Promise.resolve(row(`att-${fileId}`, fileId, "pending")),
    );
    const deps = fakeDeps(attach, [
      { items: [row("att-f1", "f1", "ingesting"), row("att-f2", "f2", "pending")], flow: "lens" },
      { items: [row("att-f1", "f1", "ready"), row("att-f2", "f2", "ingesting")], flow: "lens" },
      { items: [row("att-f1", "f1", "ready"), row("att-f2", "f2", "ready")], flow: "lens" },
    ]);
    const reading = vi.fn();
    const result = await attachAndWait(
      CHAT,
      [
        { fileId: "f1", name: "a.pdf" },
        { fileId: "f2", name: "b.pdf" },
      ],
      deps,
      reading,
    );
    expect(attach.mock.calls).toEqual([
      [CHAT, "f1"],
      [CHAT, "f2"],
    ]);
    expect(reading).toHaveBeenCalledWith(["a.pdf", "b.pdf"]);
    expect(deps.list).toHaveBeenCalledTimes(3);
    expect(result).toEqual({
      off: false,
      outcomes: [
        { fileId: "f1", name: "a.pdf", state: "ready" },
        { fileId: "f2", name: "b.pdf", state: "ready" },
      ],
    });
  });

  it("stops at once when the server does not read files (409 file_reading_off)", async () => {
    const deps = fakeDeps(() => Promise.reject(refusal(409, "file_reading_off")), []);
    const result = await attachAndWait(CHAT, [{ fileId: "f1", name: "a.pdf" }], deps);
    expect(result).toEqual({ off: true, outcomes: [] });
    expect(deps.list).not.toHaveBeenCalled();
  });

  it("names a refused file and keeps reading the others (422, 415)", async () => {
    const attach = vi.fn<ReadDeps["attach"]>((_c, fileId) => {
      if (fileId === "virus") return Promise.reject(refusal(422, "file_blocked"));
      if (fileId === "sheet") return Promise.reject(refusal(415, "unsupported_type"));
      return Promise.resolve(row("att-ok", fileId, "pending"));
    });
    const deps = fakeDeps(attach, [{ items: [row("att-ok", "ok", "ready")], flow: "lens" }]);
    const result = await attachAndWait(
      CHAT,
      [
        { fileId: "virus", name: "v.pdf" },
        { fileId: "sheet", name: "s.xlsx" },
        { fileId: "ok", name: "ok.pdf" },
      ],
      deps,
    );
    expect(result.outcomes).toEqual([
      { fileId: "virus", name: "v.pdf", state: "failed", reason: "file_blocked" },
      { fileId: "sheet", name: "s.xlsx", state: "failed", reason: "unsupported_type" },
      { fileId: "ok", name: "ok.pdf", state: "ready" },
    ]);
  });

  it("reports a file the scan quarantined or Lens could not read", async () => {
    const deps = fakeDeps(
      (_c, fileId) => Promise.resolve(row(`att-${fileId}`, fileId, "pending")),
      [{ items: [row("att-f1", "f1", "quarantined", "file_blocked"), row("att-f2", "f2", "failed")], flow: "lens" }],
    );
    const result = await attachAndWait(
      CHAT,
      [
        { fileId: "f1", name: "a.pdf" },
        { fileId: "f2", name: "b.pdf" },
      ],
      deps,
    );
    expect(result.outcomes).toEqual([
      { fileId: "f1", name: "a.pdf", state: "failed", reason: "file_blocked" },
      { fileId: "f2", name: "b.pdf", state: "failed", reason: "failed" },
    ]);
  });

  it("gives up after the timeout, polling every interval", async () => {
    const deps = fakeDeps(
      () => Promise.resolve(row("att-f1", "f1", "pending")),
      [{ items: [row("att-f1", "f1", "ingesting")], flow: "lens" }],
    );
    const result = await attachAndWait(CHAT, [{ fileId: "f1", name: "a.pdf" }], {
      ...deps,
      intervalMs: 2_000,
      timeoutMs: 10_000,
    });
    expect(deps.list).toHaveBeenCalledTimes(5);
    expect(result.outcomes).toEqual([{ fileId: "f1", name: "a.pdf", state: "failed", reason: "timeout" }]);
  });
});

describe("sendAfterReading", () => {
  const files = [{ fileId: "f1", name: "a.pdf", size: 10, kind: "PDF" }];

  it("waits for the file, then sends the question without files in the message body", async () => {
    const deps = sendDeps(
      fakeDeps(
        () => Promise.resolve(row("att-f1", "f1", "pending")),
        [{ items: [row("att-f1", "f1", "ready")], flow: "lens" }],
      ),
    );
    await sendAfterReading(CHAT, body(files), deps);
    expect(deps.notices[0]).toMatchObject({ busy: true });
    expect(deps.notices[0]?.text).toContain("Reading your file");
    expect(deps.notices.at(-1)).toBeNull();
    expect(deps.sent).toHaveLength(1);
    expect(deps.sent[0]).not.toHaveProperty("files");
    expect(Object.keys(messageBody(body(files)))).not.toContain("files");
  });

  it("says the server does not read files and still asks (409)", async () => {
    const deps = sendDeps(fakeDeps(() => Promise.reject(refusal(409, "file_reading_off")), []));
    await sendAfterReading(CHAT, body(files), deps);
    expect(deps.notices.at(-1)).toEqual({
      busy: false,
      text: "This server keeps files but doesn't read them yet. Answering without them.",
    });
    expect(deps.sent).toHaveLength(1);
  });

  it("names the virus-scan refusal and still asks (422)", async () => {
    const deps = sendDeps(fakeDeps(() => Promise.reject(refusal(422, "file_blocked")), []));
    await sendAfterReading(CHAT, body(files), deps);
    expect(deps.notices.at(-1)?.text).toBe("Couldn't read a.pdf: the virus scan blocked it. Answering without it.");
    expect(deps.sent).toHaveLength(1);
  });

  it("names an unsupported type (415)", () => {
    expect(
      resultNotice({ off: false, outcomes: [{ fileId: "f", name: "s.xlsx", state: "failed", reason: "unsupported_type" }] }),
    ).toBe("Couldn't read s.xlsx: only PDF, Word and text files can be read. Answering without it.");
  });

  it("sends nothing when the user stopped while the file was read", async () => {
    const deps = sendDeps(
      fakeDeps(
        () => Promise.resolve(row("att-f1", "f1", "pending")),
        [{ items: [row("att-f1", "f1", "ingesting")], flow: "lens" }],
      ),
    );
    await sendAfterReading(CHAT, body(files), { ...deps, stillHere: () => false });
    expect(deps.sent).toHaveLength(0);
  });

  it("asks at once when there are no files", async () => {
    const attach = vi.fn<ReadDeps["attach"]>();
    const deps = sendDeps(fakeDeps(attach, []));
    await sendAfterReading(CHAT, body(undefined), deps);
    expect(attach).not.toHaveBeenCalled();
    expect(deps.notices).toEqual([]);
    expect(deps.sent).toEqual([body(undefined)]);
  });
});
