import { describe, expect, it } from "vitest";
import { pageRoutes } from "../pages/routes";
import * as guardrails from "../api/endpoints/guardrails";
import { canWrite, firstLiveRoute, guardrailsMock, isLive, isLiveRoute, matchesRoute, mocksOn, servedByMock } from "./capabilities";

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
    for (const p of ["/knowledge/collections", "/knowledge/new", "/collection/:id", "/collection/:id/overview", "/collection/:id/documents", "/collection/c-1/documents", "/collection/:id/quality", "/collection/c-1/quality"]) {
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
    expect(tabs.sort()).toEqual(["/collection/:id", "/collection/:id/documents", "/collection/:id/overview", "/collection/:id/quality"]);
  });

  it("sends / to Collections", () => {
    expect(firstLiveRoute).toBe("/knowledge/collections");
  });

  it("makes the Personal data and Topic rails pages live, and no other guardrails page", () => {
    expect(isLiveRoute("/guardrails/pii")).toBe(true);
    expect(isLiveRoute("/guardrails/topics")).toBe(true);
    for (const p of pageRoutes.map((r) => r.path).filter((x) => x.startsWith("/guardrails/") && !["/guardrails/pii", "/guardrails/topics"].includes(x))) {
      expect(isLiveRoute(p), p).toBe(false);
    }
  });

  it("serves the mask preview but hides adding a pattern and proposing a rail change (I-9)", () => {
    expect(guardrailsMock).toBe(false);
    expect(canWrite(guardrails.maskSample)).toBe(true);
    expect(canWrite(guardrails.addPiiPattern)).toBe(false);
    expect(canWrite(guardrails.proposeTopicRail)).toBe(false);
  });
});

describe("mock handlers with live pages (VITE_GATEWAY_LIVE, VITE_GUARDRAILS_LIVE)", () => {
  const reads = ["guardrails.listPii", "guardrails.maskSample", "guardrails.listTopicRails"];

  it("answers everything while no page reads the real API", () => {
    for (const id of [...reads, "gateway.listKeys", "guardrails.listChecks"]) expect(servedByMock(id, { gateway: false, guardrails: false }), id).toBe(true);
  });

  it("leaves the two guardrails pages' reads to the API and keeps the rest", () => {
    const live = { gateway: false, guardrails: true };
    for (const id of reads) expect(servedByMock(id, live), id).toBe(false);
    for (const id of ["guardrails.addPiiPattern", "guardrails.proposeTopicRail", "guardrails.listChecks", "gateway.listKeys"]) expect(servedByMock(id, live), id).toBe(true);
  });

  it("leaves every gateway endpoint to the API with the gateway flag", () => {
    expect(servedByMock("gateway.listKeys", { gateway: true, guardrails: false })).toBe(false);
    expect(servedByMock("guardrails.listPii", { gateway: true, guardrails: false })).toBe(true);
  });
});
