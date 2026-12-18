import { http, HttpResponse } from "msw";
import { apiBase } from "config";
import { mockChats, mockArchivedChats } from "data/chats";
import { createdChats, getChatPayload } from "data/sampleChat";

export const chatHandlers = [
  http.get(`${apiBase}/chats`, ({ request }) => {
    const url = new URL(request.url);
    const group = url.searchParams.get("group");
    if (group === "archived") return HttpResponse.json({ items: mockArchivedChats });
    return HttpResponse.json({ items: mockChats });
  }),
  http.get(`${apiBase}/chats/:id`, ({ params }) => {
    const id = String(params.id);
    const stored = [...mockChats, ...mockArchivedChats].find((c) => c.id === id);
    const payload = getChatPayload(id);
    return HttpResponse.json({ ...payload, ...(stored ? { title: stored.title } : {}) });
  }),
  http.post(`${apiBase}/chats`, async ({ request }) => {
    const body = (await request.json()) as { prompt?: string };
    // A UUID, because the real backend requires one in POST /chats/{chat_id}/messages (#123).
    const id = crypto.randomUUID();
    const title = body.prompt?.trim().slice(0, 48) || "New chat";
    createdChats.set(id, { title });
    mockChats.unshift({ id, title, when: "today", updatedAt: new Date().toISOString() });
    return HttpResponse.json({ id, title }, { status: 201 });
  }),
  http.patch(`${apiBase}/chats/:id`, async ({ params, request }) => {
    const patch = (await request.json()) as { title?: string };
    const id = String(params.id);
    const stored = mockChats.find((c) => c.id === id);
    if (stored && patch.title) stored.title = patch.title;
    const made = createdChats.get(id);
    if (made && patch.title) made.title = patch.title;
    return HttpResponse.json({ ok: true });
  }),
  http.post(`${apiBase}/chats/:id\\:archive`, () => HttpResponse.json({ ok: true })),
  http.post(`${apiBase}/chats/:id\\:restore`, () => HttpResponse.json({ ok: true })),
];
