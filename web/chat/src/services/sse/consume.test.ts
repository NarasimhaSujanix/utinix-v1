import { afterEach, describe, expect, it, vi } from "vitest";
import { consumeEventStream, type SseEnvelope } from "./consume";

const streamOf = (chunks: string[], status = 200, headers?: Record<string, string>): Response => {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(c): void {
      for (const chunk of chunks) c.enqueue(enc.encode(chunk));
      c.close();
    },
  });
  return new Response(body, { status, ...(headers && { headers }) });
};

const run = async (res: Response): Promise<SseEnvelope[]> => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(res)));
  const events: SseEnvelope[] = [];
  await consumeEventStream("/x", {}, (e) => events.push(e), new AbortController().signal);
  return events;
};

afterEach(() => { vi.unstubAllGlobals(); });

describe("consumeEventStream", () => {
  it("dispatches LF-framed events", async () => {
    const ev = await run(streamOf(['event: text.delta\ndata: {"text":"hi"}\n\n']));
    expect(ev).toEqual([{ type: "text.delta", data: { text: "hi" } }]);
  });

  it("dispatches CRLF-framed events (#67)", async () => {
    const ev = await run(
      streamOf([
        'event: message.started\r\ndata: {"model_alias":"reason"}\r\n\r\n',
        'event: text.delta\r\ndata: {"text":"a"}\r\n\r\nevent: message.completed\r\ndata: {"outcome":"answered"}\r\n\r\n',
      ]),
    );
    expect(ev.map((e) => e.type)).toEqual(["message.started", "text.delta", "message.completed"]);
  });

  it("handles a CRLF pair split across chunks", async () => {
    const ev = await run(streamOf(['event: text.delta\r\ndata: {"text":"a"}\r', "\n\r", "\n"]));
    expect(ev).toHaveLength(1);
  });

  it("ignores heartbeat comments and frames without data", async () => {
    const ev = await run(streamOf([": hb\n\n", "event: x\n\n"]));
    expect(ev).toEqual([]);
  });

  it("throws the Problem title for a non-OK response (#124)", async () => {
    const res = new Response(JSON.stringify({ title: "Rate limited" }), { status: 429, headers: { "content-type": "application/problem+json" } });
    await expect(run(res)).rejects.toThrow("Rate limited");
  });

  it("falls back to the status when the body is not a Problem", async () => {
    await expect(run(new Response("nope", { status: 502 }))).rejects.toThrow("stream failed: 502");
  });
});
