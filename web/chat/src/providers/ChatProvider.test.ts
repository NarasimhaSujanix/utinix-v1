import { describe, expect, it } from "vitest";
import type { Message } from "components/blocks/types";
import type { Source } from "services/api/types";
import {
  chatReducer,
  ignoredAfterStop,
  initialChatState,
  planResend,
  resendVia,
  retryLastId,
  stopThenAbort,
  type Resend,
} from "./ChatProvider";

const src = (id: string, excerpt: string): Source => ({
  id,
  title: "HR Leave Rules",
  kind: "knowledge-article",
  via: "c1",
  excerpt,
  accessOk: true,
  retrievedAt: "2026-12-17T00:00:00Z",
});

const streaming = (id: string): Message => ({ id, role: "assistant", createdAt: "2026-12-17T00:00:00Z", streaming: true });

describe("chatReducer", () => {
  it("keeps two citations from one document separate (#125)", () => {
    let s = chatReducer(initialChatState, { type: "addCitation", ref: 1, source: src("dv1#1", "quote one") });
    s = chatReducer(s, { type: "addCitation", ref: 2, source: src("dv1#2", "quote two") });
    expect(s.citationRefs[1]).toBe("dv1#1");
    expect(s.citationRefs[2]).toBe("dv1#2");
    expect(s.sources["dv1#1"]?.excerpt).toBe("quote one");
    expect(s.sources["dv1#2"]?.excerpt).toBe("quote two");
  });

  it("leaves the streaming state when the stream fails (#124)", () => {
    let s = chatReducer(initialChatState, { type: "addMessage", message: streaming("m1") });
    expect(s.streamingMessageId).toBe("m1");
    s = chatReducer(s, { type: "fail", code: "stream_incomplete" });
    expect(s.streamingMessageId).toBeNull();
    expect(s.messages[0]?.streaming).toBe(false);
    expect(s.messages[0]?.outcome).toBe("partial");
    expect(s.error?.code).toBe("stream_incomplete");
  });

  it("completes a message and clears the streaming id", () => {
    let s = chatReducer(initialChatState, { type: "addMessage", message: streaming("m1") });
    s = chatReducer(s, { type: "complete", id: "m1", outcome: "answered" });
    expect(s.streamingMessageId).toBeNull();
    expect(s.messages[0]?.outcome).toBe("answered");
  });
});

describe("stopping a message (#261)", () => {
  it("asks the server to stop before it closes the stream", async () => {
    const calls: string[] = [];
    await stopThenAbort(
      () => {
        calls.push("stop");
        return Promise.resolve();
      },
      () => calls.push("abort"),
      () => calls.push("error"),
    );
    expect(calls).toEqual(["stop", "abort"]);
  });

  it("still closes the stream when the stop request fails", async () => {
    const calls: string[] = [];
    await stopThenAbort(
      () => Promise.reject(new Error("404")),
      () => calls.push("abort"),
      () => calls.push("error"),
    );
    expect(calls).toEqual(["error", "abort"]);
  });

  it("ignores late events for the stopped message except message.stopped", () => {
    expect(ignoredAfterStop("m1", "m1", "text.delta")).toBe(true);
    expect(ignoredAfterStop("m1", "m1", "message.completed")).toBe(true);
    expect(ignoredAfterStop("m1", "m1", "message.stopped")).toBe(false);
    expect(ignoredAfterStop("m2", "m1", "text.delta")).toBe(false);
    expect(ignoredAfterStop("m1", null, "text.delta")).toBe(false);
  });
});

describe("retry keeps earlier turns (#377)", () => {
  const at = "2026-12-17T00:00:00Z";
  const user = (id: string, text: string): Message => ({ id, role: "user", createdAt: at, text });
  const answer = (id: string): Message => ({ id, role: "assistant", createdAt: at, text: id, outcome: "answered" });
  const turns = (): Message[] => [user("u1", "one"), answer("a1"), user("u2", "two"), answer("a2")];
  const ids = (ms: Message[]): string[] => ms.map((m) => m.id);

  // A chat whose last send failed before an answer started: a trailing user message and an error.
  const failedSend = () => {
    let s = chatReducer(initialChatState, { type: "openChat", chatId: "c1", messages: turns(), citations: {}, ready: true });
    s = chatReducer(s, { type: "addMessage", message: user("u3", "three") });
    return chatReducer(s, { type: "fail", code: "stream_failed" });
  };

  it("retries a trailing failed prompt itself, not the answer before it", () => {
    const s = failedSend();
    expect(retryLastId(s.messages)).toBe("u3");
    expect(planResend(s.messages, "u3")).toEqual({ userId: "u3", text: "three" });
  });

  it("retries an answer by the prompt before it", () => {
    expect(planResend(turns(), "a2")).toEqual({ userId: "u2", text: "two" });
    expect(planResend(turns(), "a2", "two, edited")).toEqual({ userId: "u2", text: "two, edited" });
    expect(planResend(turns(), "nope")).toBeNull();
  });

  it("failed send, then retry three times: earlier prompts survive", () => {
    let s = failedSend();
    const before = ids(s.messages);
    for (let i = 0; i < 3; i += 1) {
      const id = retryLastId(s.messages);
      expect(id).toBe("u3");
      expect(planResend(s.messages, id ?? "")?.userId).toBe("u3");
      s = chatReducer(s, { type: "clearError" });
      // The restream fails before message.started: nothing may have been removed.
      s = chatReducer(s, { type: "fail", code: "stream_failed" });
      expect(ids(s.messages)).toEqual(before);
    }
    s = chatReducer(s, {
      type: "resendStarted",
      userId: "u3",
      text: "three",
      message: { id: "a3", role: "assistant", createdAt: at, streaming: true },
    });
    expect(ids(s.messages)).toEqual(["u1", "a1", "u2", "a2", "u3", "a3"]);
    expect(s.streamingMessageId).toBe("a3");
    expect(s.error).toBeNull();
  });

  it("replaces the old answer only once the new one starts", () => {
    let s = chatReducer(initialChatState, { type: "openChat", chatId: "c1", messages: turns(), citations: {}, ready: true });
    s = chatReducer(s, {
      type: "resendStarted",
      userId: "u2",
      text: "two, edited",
      message: { id: "a2b", role: "assistant", createdAt: at, streaming: true },
    });
    expect(ids(s.messages)).toEqual(["u1", "a1", "u2", "a2b"]);
    expect(s.messages[2]?.text).toBe("two, edited");
  });

  it("sends exactly one stream request per retry", () => {
    const sent: Resend[] = [];
    expect(resendVia(turns(), "a2", (p) => sent.push(p))).toBe(true);
    expect(sent).toEqual([{ userId: "u2", text: "two" }]);
    expect(resendVia(turns(), "nope", (p) => sent.push(p))).toBe(false);
    expect(sent).toHaveLength(1);
  });
});
