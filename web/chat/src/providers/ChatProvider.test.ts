import { describe, expect, it } from "vitest";
import type { Message } from "components/blocks/types";
import type { Source } from "services/api/types";
import { chatReducer, ignoredAfterStop, initialChatState, stopThenAbort } from "./ChatProvider";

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
