import { describe, expect, it } from "vitest";
import type { ReadQualityDocument } from "../../api/live/readQuality";
import { byProblem, isEarlierReading, pageRanges, standing, titleOf, underWay } from "./ReadQualityLabels";

const doc = (job: string, reading: string): ReadQualityDocument => ({
  job: { job_id: job, collection_id: "c", state: "succeeded", chunk_count: 1, failures: [] },
  title: "Leave policy", file_name: "leave-2027.pdf", version_no: 1, in_force: true,
  reading: { job_id: reading, kind: "typed", quality: 98, parts: 1, clean: 1, tables: 0, tables_clean: 0, scripts: [], concerns: [] },
});

describe("a document's name beside its figures", () => {
  it("is the file's when the figures are of that file", () => {
    expect(isEarlierReading(doc("new", "new"))).toBe(false);
    expect(titleOf(doc("new", "new"))).toBe("leave-2027.pdf");
    expect(standing(doc("new", "new"))).toBe("Version 1 in force · Leave policy");
  });

  it("is never a newer file's: an owner would check the wrong one", () => {
    expect(titleOf(doc("new", "old"))).toBe("Leave policy");
    expect(standing(doc("new", "old"))).toBe("Version 1 in force · Latest file: leave-2027.pdf");
  });
});

it("keeps following a job the worker will try again", () => {
  expect(["pending", "running", "failed"].every((s) => underWay(s as "failed"))).toBe(true);
  expect(underWay("quarantined") || underWay("held") || underWay("succeeded")).toBe(false);
});

it("says where each problem is", () => {
  expect(pageRanges([7, 3, 5, 6, 5])).toBe("3, 5–7");
  expect(byProblem([{ problem: "unsure", page: 2 }, { problem: "picture_not_read" }, { problem: "unsure" }])).toEqual([
    { problem: "unsure", where: "Page 2, and pictures" },
    { problem: "picture_not_read", where: "In this file" },
  ]);
});
