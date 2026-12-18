import { afterEach, describe, expect, it, vi } from "vitest";

const load = async (realChat: boolean): Promise<{ method: string; path: string }[]> => {
  vi.resetModules();
  vi.stubEnv("VITE_REAL_CHAT", realChat ? "1" : "0");
  const { handlers } = await import("./index");
  return handlers.map((h) => h.info as { method: string; path: string });
};

const isMessagePost = (h: { method: string; path: string }): boolean =>
  h.method === "POST" && typeof h.path === "string" && /\/chats\/:\w+\/messages$/.test(h.path);

afterEach(() => { vi.unstubAllEnvs(); });

describe("mock handlers and VITE_REAL_CHAT", () => {
  it("keeps the message POST handler when the flag is off", async () => {
    expect((await load(false)).some(isMessagePost)).toBe(true);
  });

  it("drops only the message POST handler when the flag is on", async () => {
    const off = await load(false);
    const on = await load(true);
    expect(on.some(isMessagePost)).toBe(false);
    expect(on.length).toBe(off.length - off.filter(isMessagePost).length);
  });
});
