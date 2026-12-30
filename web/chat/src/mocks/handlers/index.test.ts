import { afterEach, describe, expect, it, vi } from "vitest";

const load = async (realChat: boolean): Promise<{ method: string; path: string }[]> => {
  vi.resetModules();
  vi.stubEnv("VITE_REAL_CHAT", realChat ? "1" : "0");
  const { handlers } = await import("./index");
  return handlers.map((h) => h.info as { method: string; path: string });
};

const isMessagePost = (h: { method: string; path: string }): boolean =>
  h.method === "POST" && typeof h.path === "string" && /\/chats\/:\w+\/messages$/.test(h.path);

const isStoredChat = (h: { method: string; path: string }): boolean =>
  ["GET", "POST", "DELETE"].includes(h.method) && typeof h.path === "string" && /\/v1\/chats(\/:\w+)?$/.test(h.path);

const isUpload = (h: { method: string; path: string }): boolean =>
  h.method === "POST" && typeof h.path === "string" && /\/uploads$/.test(h.path);

const isFiles = (h: { method: string; path: string }): boolean =>
  typeof h.path === "string" && /\/v1\/files(\/|$)/.test(h.path);

const isChatFiles = (h: { method: string; path: string }): boolean =>
  typeof h.path === "string" && /\/chats\/:\w+\/attachments$/.test(h.path);

const isKnowledgeRead = (h: { method: string; path: string }): boolean =>
  h.method === "GET" && typeof h.path === "string" && /\/v1\/knowledge(\/:\w+(\/docs)?)?$/.test(h.path);

const isKnowledgeReview = (h: { method: string; path: string }): boolean =>
  typeof h.path === "string" && /\/v1\/knowledge\/:\w+\/(docs\\:suggest|review\/.+)$/.test(h.path);

afterEach(() => { vi.unstubAllEnvs(); });

describe("mock handlers and VITE_REAL_CHAT", () => {
  it("keeps the message POST handler when the flag is off", async () => {
    expect((await load(false)).some(isMessagePost)).toBe(true);
  });

  it("drops the message POST and the stored-chat handlers when the flag is on", async () => {
    const off = await load(false);
    const on = await load(true);
    expect(on.some(isMessagePost)).toBe(false);
    // The server picks chat ids and answers only in chats it created, so create, list, reopen and
    // delete go to it as well; rename and the rest stay mocked.
    expect(on.some(isStoredChat)).toBe(false);
    expect(off.some(isStoredChat)).toBe(true);
    // The composer's upload goes to the server too (Vault's object store); its sign/finish stay mocked.
    expect(on.some(isUpload)).toBe(false);
    expect(off.some(isUpload)).toBe(true);
    expect(on.some((h) => h.method === "POST" && /\/uploads\/sign$/.test(h.path))).toBe(true);
    // So does Utinix Files, where the server keeps those uploads (UTINIX_FILES).
    expect(on.some(isFiles)).toBe(false);
    expect(off.some(isFiles)).toBe(true);
    // Attaching a file to a chat and listing its files go to the server that stores the chat.
    expect(on.some(isChatFiles)).toBe(false);
    expect(off.filter(isChatFiles).length).toBe(2);
    // The knowledge reads (list, one collection, its documents) and the files sent in for review
    // go to the server; the rest of Knowledge stays mocked but is hidden there (knowledgeEdits).
    expect(on.some(isKnowledgeReview)).toBe(false);
    expect(off.filter(isKnowledgeReview).length).toBe(3);
    expect(on.some(isKnowledgeRead)).toBe(false);
    expect(off.filter(isKnowledgeRead).length).toBe(3);
    expect(on.some((h) => h.method === "POST" && /\/knowledge\/:\w+\/docs$/.test(h.path))).toBe(true);
    const dropped = off.filter(
      (h) => isMessagePost(h) || isStoredChat(h) || isUpload(h) || isFiles(h) || isChatFiles(h) || isKnowledgeRead(h) || isKnowledgeReview(h),
    ).length;
    expect(on.length).toBe(off.length - dropped);
    expect(on.some((h) => h.method === "PATCH" && /\/chats\/:\w+$/.test(h.path))).toBe(true);
  });
});
