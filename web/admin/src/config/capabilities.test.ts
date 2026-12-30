import { describe, expect, it } from "vitest";
import { pageRoutes } from "../pages/routes";
import { firstLiveRoute, isLive, isLiveRoute, matchesRoute, mocksOn } from "./capabilities";

describe("live routes (#54, AD-KN-01/02/03)", () => {
  it("runs with mocks off, as a real build does", () => {
    expect(mocksOn).toBe(false);
  });

  it("matches a route pattern against itself and against real paths", () => {
    expect(matchesRoute("/collection/:id", "/collection/:id")).toBe(true);
    expect(matchesRoute("/collection/:id", "/collection/c-1")).toBe(true);
    expect(matchesRoute("/collection/:id", "/collection/")).toBe(false);
    expect(matchesRoute("/collection/:id", "/collection/c-1/documents")).toBe(false);
    expect(matchesRoute("/knowledge/new", "/knowledge/new")).toBe(true);
  });

  it("makes the collections pages live", () => {
    for (const p of ["/knowledge/collections", "/knowledge/new", "/collection/:id", "/collection/:id/overview", "/collection/:id/documents", "/collection/c-1/documents"]) {
      expect(isLive(p), p).toBe(true);
    }
  });

  it("keeps everything else hidden", () => {
    for (const p of ["/", "/knowledge/sources", "/knowledge/gaps", "/collection/c-1/settings", "/assistant/:id", "/agent/:id"]) {
      expect(isLiveRoute(p), p).toBe(false);
    }
  });

  it("only lists tabs the collection page has", () => {
    const tabs = pageRoutes.map((r) => r.path).filter((p) => p.startsWith("/collection/"));
    expect(tabs.sort()).toEqual(["/collection/:id", "/collection/:id/documents", "/collection/:id/overview"]);
  });

  it("sends / to Collections", () => {
    expect(firstLiveRoute).toBe("/knowledge/collections");
  });
});
