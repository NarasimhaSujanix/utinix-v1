import { csrfToken } from "lib/csrf";
import axios from "../axios/axiosInstance";
import { consumeEventStream, type SseEnvelope } from "../sse/consume";
import { apiBase } from "config";
import type { SendMessageBody } from "./types";

export type { SendMessageBody } from "./types";

export interface ChatSummary {
  id: string;
  title: string;
  when: string;
  pinned: boolean;
  snippet?: string;
}

export interface ChatCreateInput {
  prompt: string;
  assistantId?: string;
  projectId?: string;
  tools?: string[];
  attachments?: string[];
}

export const chatsApi = {
  list: async (params?: { group?: "pinned" | "archived" }): Promise<{ items: ChatSummary[] }> => {
    const { data } = await axios.get<{ items: ChatSummary[] }>("/chats", { params });
    return data;
  },
  get: async (id: string): Promise<unknown> => {
    const { data } = await axios.get<unknown>(`/chats/${id}`);
    return data;
  },
  create: async (input: ChatCreateInput): Promise<{ id: string }> => {
    const { data } = await axios.post<{ id: string }>("/chats", input);
    return data;
  },
  rename: async (id: string, title: string): Promise<void> => {
    await axios.patch(`/chats/${id}`, { title });
  },
  patch: async (id: string, patch: Record<string, unknown>): Promise<void> => {
    await axios.patch(`/chats/${id}`, patch);
  },
  archive: async (id: string): Promise<void> => {
    await axios.post(`/chats/${id}:archive`);
  },
  restore: async (id: string): Promise<void> => {
    await axios.post(`/chats/${id}:restore`);
  },
};

export interface SendMessageHandle {
  abort: () => void;
  stop: () => void;
  wait: Promise<void>;
}

/**
 * The request body for `postChatMessage`: the question and the model picked in the menu.
 * chat.yaml NewMessage has `additionalProperties: false` and rejects the fields Weave cannot
 * honour yet, so nothing else is sent. Without `modelId` the server always answers with its own
 * model, even when the user picked Claude (ADR 0030).
 */
export const messageBody = (body: SendMessageBody): { content: string; modelId?: string } => ({
  content: body.text,
  ...(body.modelId !== "" && { modelId: body.modelId }),
});

export const sendMessage = (
  chatId: string,
  body: SendMessageBody,
  onEvent: (evt: SseEnvelope) => void,
  lastSeq?: number,
): SendMessageHandle => {
  const abort = new AbortController();
  const headers: Record<string, string> = { "content-type": "application/json" };
  const token = csrfToken();
  if (token) headers["X-CSRF-Token"] = token;
  if (lastSeq !== undefined) {
    headers["Last-Event-ID"] = String(lastSeq);
  }
  const wait = consumeEventStream(
    `${apiBase}/chats/${chatId}/messages`,
    {
      method: "POST",
      body: JSON.stringify(messageBody(body)),
      headers,
    },
    onEvent,
    abort.signal,
  );
  const abortFn = (): void => { abort.abort(); };
  return {
    abort: abortFn,
    stop: abortFn,
    wait,
  };
};

export const stopMessage = async (messageId: string): Promise<void> => {
  await axios.post(`/messages/${messageId}:stop`);
};

export const retryMessage = async (messageId: string): Promise<void> => {
  await axios.post(`/messages/${messageId}:retry`);
};

export const editUserMessage = async (messageId: string, text: string): Promise<void> => {
  await axios.patch(`/messages/${messageId}`, { text });
};

export const submitFeedback = async (
  messageId: string,
  body: { thumb: "up" | "down"; reasons?: string[]; note?: string },
): Promise<void> => {
  await axios.post(`/messages/${messageId}:feedback`, body);
};

export const approveAction = async (
  messageId: string,
  index: number,
): Promise<{ ref: string; submittedAt: string }> => {
  const { data } = await axios.post<{ ref: string; submittedAt: string }>(
    `/messages/${messageId}/actions/${String(index)}:approve`,
  );
  return data;
};

export const cancelAction = async (messageId: string, index: number): Promise<void> => {
  await axios.post(`/messages/${messageId}/actions/${String(index)}:cancel`);
};

export const patch = async (id: string, body: Record<string, unknown>): Promise<void> => {
  await axios.patch(`/chats/${id}`, body);
};

export const archive = async (id: string): Promise<void> => {
  await axios.post(`/chats/${id}:archive`);
};

export const restore = async (id: string): Promise<void> => {
  await axios.post(`/chats/${id}:restore`);
};

export const remove = async (id: string): Promise<void> => {
  await axios.delete(`/chats/${id}`);
};

export const bulkDelete = async (ids: string[]): Promise<void> => {
  await axios.post(`/chats:bulkDelete`, { ids });
};

export const bulkArchive = async (ids: string[]): Promise<void> => {
  await axios.post(`/chats:bulkArchive`, { ids });
};

export const share = async (
  id: string,
  body: { scope: string; invitees: Array<{ id: string; name: string }> },
): Promise<{ url?: string }> => {
  const { data } = await axios.post<{ url?: string }>(`/chats/${id}:share`, body);
  return data;
};
