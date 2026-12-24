import { getResponse } from "msw";
import { describe, expect, it } from "vitest";
import { apiBase } from "config";
import { assistantById } from "data/assistants";
import { assistantsHandlers } from "./assistants";

const link = (assistantId: string, collectionId: string): Promise<Response | undefined> =>
  getResponse(
    assistantsHandlers,
    new Request(`http://localhost${apiBase}/assistants/${assistantId}/collections`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ collectionId }),
    }),
    // Node has no page origin, so tell MSW what the relative handler paths are relative to.
    { baseUrl: "http://localhost" },
  );

describe("mock POST /assistants/{id}/collections (Add to my assistant)", () => {
  it("adds a collection the assistant does not search yet", async () => {
    const res = await link("draft", "k_tariff");
    expect(res?.status).toBe(204);
    const hits = assistantById("draft")?.collections.filter((c) => c.name === "Tariff orders and supply code") ?? [];
    expect(hits).toEqual([expect.objectContaining({ on: true })]);
  });

  it("turns an existing collection back on instead of adding it twice", async () => {
    const reg = assistantById("reg");
    const before = reg?.collections.length;
    const tariff = reg?.collections.find((c) => c.name === "Tariff orders and supply code");
    if (tariff) tariff.on = false;
    expect((await link("reg", "k_tariff"))?.status).toBe(204);
    expect(reg?.collections.length).toBe(before);
    expect(tariff?.on).toBe(true);
  });

  it("refuses an assistant the user does not own", async () => {
    expect((await link("hr", "k_tariff"))?.status).toBe(403);
  });

  it("returns 404 for an unknown collection", async () => {
    expect((await link("draft", "k_nope"))?.status).toBe(404);
  });
});
