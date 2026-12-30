import { afterEach, describe, expect, it, vi } from "vitest";
import { axiosInstance } from "services/axios/client";
import { attachFile, listChatFiles, type ChatFile } from "./chatFiles";

const CHAT = "6f1c2a8e-0b7d-4d3e-9a51-2f4b8c9d0e1f";
const FILE = "0d9e8f7a-6b5c-4d3e-8f21-0a1b2c3d4e5f";

const row: ChatFile = {
  id: "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
  fileId: FILE,
  name: "tariff-order.pdf",
  kind: "pdf",
  size: 2048,
  status: "pending",
  chunks: null,
  error: null,
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("chat files client (chat.yaml attachChatFile, listChatFiles)", () => {
  it("attaches an upload to the chat with only its fileId", async () => {
    const post = vi.spyOn(axiosInstance, "post").mockResolvedValue({ data: row });
    await expect(attachFile(CHAT, FILE)).resolves.toEqual(row);
    expect(post).toHaveBeenCalledWith(`/chats/${CHAT}/attachments`, { fileId: FILE });
  });

  it("lists the chat's files and the server's file flow", async () => {
    const list = { items: [{ ...row, status: "ready", chunks: 4 }], flow: "lens" };
    const get = vi.spyOn(axiosInstance, "get").mockResolvedValue({ data: list });
    await expect(listChatFiles(CHAT)).resolves.toEqual(list);
    expect(get).toHaveBeenCalledWith(`/chats/${CHAT}/attachments`);
  });

  it("passes a refusal through with its code", async () => {
    const refusal = Object.assign(new Error("Files are kept but not read on this server"), {
      status: 409,
      code: "file_reading_off",
    });
    vi.spyOn(axiosInstance, "post").mockRejectedValue(refusal);
    await expect(attachFile(CHAT, FILE)).rejects.toMatchObject({ status: 409, code: "file_reading_off" });
  });
});
