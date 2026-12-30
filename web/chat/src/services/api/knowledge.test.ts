import { afterEach, describe, expect, it, vi } from "vitest";
import { axiosInstance } from "services/axios/client";
import { formatDay, suggestDoc } from "./knowledge";

const editsWith = async (env: { mock: boolean; real: boolean }): Promise<boolean> => {
  vi.resetModules();
  vi.stubEnv("VITE_FEATURE_MOCK", env.mock ? "1" : "0");
  vi.stubEnv("VITE_REAL_CHAT", env.real ? "1" : "0");
  return (await import("./knowledge")).knowledgeEdits;
};

afterEach(() => { vi.unstubAllEnvs(); });

describe("knowledgeEdits", () => {
  it("is on only where the mock API answers knowledge", async () => {
    expect(await editsWith({ mock: true, real: false })).toBe(true);
  });
  it("is off wherever the real backend answers, which has none of them", async () => {
    expect(await editsWith({ mock: true, real: true })).toBe(false);
    expect(await editsWith({ mock: false, real: false })).toBe(false);
    expect(await editsWith({ mock: false, real: true })).toBe(false);
  });
});

describe("suggestDoc", () => {
  it("sends the reason before the file, and no empty reason", async () => {
    const post = vi.spyOn(axiosInstance, "post").mockResolvedValue({ data: {} });
    const file = new File(["x"], "a.txt");
    await suggestDoc("c1", file, " Asked for ");
    await suggestDoc("c1", file, "  ");
    const forms = post.mock.calls.map(([, form]) => [...(form as FormData).keys()]);
    expect(post.mock.calls[0]?.[0]).toBe("/knowledge/c1/docs:suggest");
    expect(forms).toEqual([["reason", "file"], ["file"]]);
    post.mockRestore();
  });
});

describe("formatDay", () => {
  it("shows the server's ISO time as a day in India's calendar", () => {
    expect(formatDay("2026-12-29T20:00:00Z")).toBe("30 Dec 2026");
    expect(formatDay("2026-04-01T00:00:00+05:30")).toBe("1 Apr 2026");
  });
  it("leaves the mock's ready-made text and empty values alone", () => {
    expect(formatDay("1 Apr 2025")).toBe("1 Apr 2025");
    expect(formatDay(undefined)).toBe("");
    expect(formatDay("2026-13-45Tnonsense")).toBe("2026-13-45Tnonsense");
  });
});
