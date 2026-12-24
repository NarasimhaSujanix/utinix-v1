import { describe, expect, it } from "vitest";
import { mockArtifacts } from "data/artifacts";
import { refConversations } from "data/refConversations";
import { sourceById } from "data/sources";
import { getChatPayload } from "data/sampleChat";

describe("reference conversations", () => {
  it("serves c1 with the file, table, artifact card and follow-ups", () => {
    const c1 = getChatPayload("c1");
    expect(c1.messages[0]?.files?.[0]?.name).toBe("division_master.xlsx");
    const a = c1.messages[1];
    expect(a?.thinkingSecs).toBe(9);
    expect(a?.toolCalls).toHaveLength(3);
    expect(a?.blocks?.map((b) => b.type)).toEqual(["paragraph", "table", "paragraph", "art", "source-chips"]);
    expect(a?.followups).toHaveLength(3);
  });

  it("only refers to artifacts and sources that exist", () => {
    const artIds = new Set(mockArtifacts.map((x) => x.id));
    for (const msgs of Object.values(refConversations)) {
      for (const m of msgs) {
        for (const b of m.blocks ?? []) {
          if (b.type === "art") expect(artIds.has(b.artifactId), b.artifactId).toBe(true);
          if (b.type === "source-chips") b.ids.forEach((id) => { expect(sourceById(id), id).toBeDefined(); });
        }
        Object.values(m.citations ?? {}).forEach((id) => { expect(sourceById(id), id).toBeDefined(); });
      }
    }
  });

  it("never carries markup from the reference HTML", () => {
    const json = JSON.stringify(refConversations);
    expect(json).not.toMatch(/<\/?(b|span|button|code|del|ins|div|p|a|i)[ >]/);
  });
});
