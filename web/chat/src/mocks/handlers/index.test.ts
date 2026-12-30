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

// The composer's model menu, and Knowledge with each file's Read Quality.
const isServed = (h: { method: string; path: string }): boolean =>
  typeof h.path === "string" && /\/v1\/(models|knowledge(\/.*)?)$/.test(h.path);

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
    const dropped = off.filter(
      (h) => isMessagePost(h) || isStoredChat(h) || isUpload(h) || isFiles(h) || isChatFiles(h) || isServed(h),
    ).length;
    expect(on.length).toBe(off.length - dropped);
    expect(on.some((h) => h.method === "PATCH" && /\/chats\/:\w+$/.test(h.path))).toBe(true);
  });

  it("leaves the model menu and Knowledge to the server when the flag is on", async () => {
    expect((await load(false)).some(isServed)).toBe(true);
    const on = await load(true);
    expect(on.some(isServed)).toBe(false);
    // An assistant's own knowledge list has no backend yet, so it stays mocked.
    expect(on.some((h) => /\/assistants\/:\w+\/knowledge/.test(h.path))).toBe(
      (await load(false)).some((h) => /\/assistants\/:\w+\/knowledge/.test(h.path)),
    );
  });
});

describe("knowledgeActions", () => {
  const actions = async (mock: string, real: string): Promise<boolean> => {
    vi.resetModules();
    vi.stubEnv("VITE_FEATURE_MOCK", mock);
    vi.stubEnv("VITE_REAL_CHAT", real);
    return (await import("config")).knowledgeActions;
  };

  it("shows suggest, review and remove only where the mock API answers Knowledge", async () => {
    expect(await actions("1", "0")).toBe(true);
    expect(await actions("1", "1")).toBe(false);
    expect(await actions("0", "0")).toBe(false);
  });
});
