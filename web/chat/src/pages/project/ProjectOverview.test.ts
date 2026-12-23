import { describe, expect, it } from "vitest";
import type { ChatSummary } from "services/api/types";
import { sortChats } from "./ProjectOverview";

const at = (h: number): string => new Date(Date.UTC(2026, 11, 18, 12 - h)).toISOString();
const chat = (id: string, title: string, hoursAgo: number): ChatSummary =>
  ({ id, title, previewText: "", projectId: "p1", when: "today", updatedAt: at(hoursAgo) });

describe("sortChats", () => {
  const chats = [chat("a", "Minutes", 6), chat("b", "Compare bids", 8), chat("c", "Zero consumption", 2)];

  it("puts the newest first for Most recent, whatever the server order", () => {
    expect(sortChats(chats, "recent").map((c) => c.id)).toEqual(["c", "a", "b"]);
  });
  it("puts the oldest first for Oldest", () => {
    expect(sortChats(chats, "oldest").map((c) => c.id)).toEqual(["b", "a", "c"]);
  });
  it("sorts by title for Name and does not change the input", () => {
    expect(sortChats(chats, "name").map((c) => c.id)).toEqual(["b", "a", "c"]);
    expect(chats.map((c) => c.id)).toEqual(["a", "b", "c"]);
  });
});
