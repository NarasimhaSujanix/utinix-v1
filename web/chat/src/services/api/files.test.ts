import { describe, expect, it } from "vitest";
import { anyBusy, fileStatus, formatSize, type FileItem } from "./files";

const file = (over: Partial<FileItem> = {}): FileItem => ({
  id: "0192f000-0000-7000-8000-000000000001",
  kind: "file",
  name: "bill.pdf",
  access: "owner",
  ownerIsMe: true,
  size: 2048,
  scan: "clean",
  reading: null,
  shared: false,
  createdAt: "2026-12-30T10:00:00Z",
  updatedAt: "2026-12-30T10:00:00Z",
  ...over,
});

describe("fileStatus", () => {
  it("is scanning until the virus scan has a verdict", () => {
    expect(fileStatus(file({ scan: "pending" }))).toBe("scanning");
    expect(fileStatus(file({ scan: "pending", reading: "reading" }))).toBe("scanning");
  });
  it("is reading while Lens reads it into a chat, then ready", () => {
    expect(fileStatus(file({ reading: "reading" }))).toBe("reading");
    expect(fileStatus(file({ reading: "read" }))).toBe("ready");
    expect(fileStatus(file())).toBe("ready");
  });
  it("is failed when the scan blocks it or Lens cannot read it", () => {
    expect(fileStatus(file({ scan: "blocked" }))).toBe("failed");
    expect(fileStatus(file({ reading: "failed" }))).toBe("failed");
  });
});

describe("anyBusy", () => {
  it("asks for another look only while a file is scanning or being read", () => {
    expect(anyBusy([file(), file({ scan: "pending" })])).toBe(true);
    expect(anyBusy([file({ reading: "reading" })])).toBe(true);
    expect(anyBusy([file(), file({ scan: "blocked" })])).toBe(false);
    expect(anyBusy([file({ kind: "folder", scan: null })])).toBe(false);
  });
});

describe("formatSize", () => {
  it("reads like a desktop", () => {
    expect(formatSize(512)).toBe("512 B");
    expect(formatSize(2048)).toBe("2 KB");
    expect(formatSize(5 * 1_048_576)).toBe("5.0 MB");
    expect(formatSize(null)).toBe("");
  });
});
