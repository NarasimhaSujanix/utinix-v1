import { describe, expect, it } from "vitest";
import type { IngestionStatus } from "../../api/live/ingestions";
import { isScanning, jobLabel } from "./IngestionLabels";

const failed = (detail_code: string): IngestionStatus => ({
  job_id: "j", collection_id: "c", state: "failed", chunk_count: 0,
  failures: [{ reason: "dependency_unavailable", detail_code, retryable: true }],
});

describe("jobLabel", () => {
  it("shows a job that waits for its virus scan as that, not as failed", () => {
    expect(isScanning(failed("scan_pending"))).toBe(true);
    expect(jobLabel(failed("scan_pending")).label).toBe("Virus scan");
  });

  it("still says a real outage failed", () => {
    expect(jobLabel(failed("ocr_unavailable")).label).toBe("Failed, will retry");
  });
});
