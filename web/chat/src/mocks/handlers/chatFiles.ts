import { http, HttpResponse } from "msw";
import { apiBase } from "config";
import type { ChatFile } from "services/api/chatFiles";

// The chat's files (chat.yaml attachChatFile, listChatFiles) in the lens flow: a file reads as
// `ingesting` for a few seconds after it is attached, then `ready`, like the Lens worker.
const READ_MS = 3_000;
const store = new Map<string, Array<{ row: ChatFile; at: number }>>();

const current = (entry: { row: ChatFile; at: number }): ChatFile =>
  Date.now() - entry.at >= READ_MS ? { ...entry.row, status: "ready", chunks: 3 } : entry.row;

export const chatFilesHandlers = [
  http.post(`${apiBase}/chats/:chatId/attachments`, async ({ params, request }) => {
    const body = (await request.json()) as { fileId?: unknown };
    if (typeof body.fileId !== "string" || body.fileId === "") {
      return HttpResponse.json(
        { type: "about:blank", title: "The chat id or the file id is not valid", status: 400, code: "invalid_request" },
        { status: 400 },
      );
    }
    const chatId = String(params.chatId);
    const row: ChatFile = {
      id: crypto.randomUUID(),
      fileId: body.fileId,
      name: "Your file",
      kind: "pdf",
      size: 0,
      status: "ingesting",
      chunks: null,
      error: null,
    };
    store.set(chatId, [...(store.get(chatId) ?? []), { row, at: Date.now() }]);
    return HttpResponse.json(row, { status: 201 });
  }),
  http.get(`${apiBase}/chats/:chatId/attachments`, ({ params }) =>
    HttpResponse.json({ items: (store.get(String(params.chatId)) ?? []).map(current), flow: "lens" }),
  ),
];
