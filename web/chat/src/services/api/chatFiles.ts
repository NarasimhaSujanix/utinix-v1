import axios from "../axios/axiosInstance";

// A chat's files (contracts/openapi/chat.yaml attachChatFile, listChatFiles; ADR 0035).
// An upload (POST /uploads) is only stored; attaching it asks Lens to read it into the chat.

export type ChatFileStatus = "pending" | "ingesting" | "ready" | "failed" | "quarantined";

/** contract ChatFile */
export interface ChatFile {
  id: string;
  fileId: string;
  name: string;
  kind: "pdf" | "docx" | "txt";
  size: number;
  status: ChatFileStatus;
  /** Set when ready. */
  chunks?: number | null;
  /** A reason code when failed or quarantined. */
  error?: string | null;
}

export interface ChatFileList {
  items: ChatFile[];
  flow: "lens" | "normal";
}

/** Ask Lens to read an uploaded file into this chat. Refusals reject with an ApiError `code`. */
export const attachFile = async (chatId: string, fileId: string): Promise<ChatFile> => {
  const { data } = await axios.post<ChatFile>(`/chats/${encodeURIComponent(chatId)}/attachments`, { fileId });
  return data;
};

/** The chat's files and how far each has been read. */
export const listChatFiles = async (chatId: string): Promise<ChatFileList> => {
  const { data } = await axios.get<ChatFileList>(`/chats/${encodeURIComponent(chatId)}/attachments`);
  return data;
};
