import { mockEnabled, realChat } from "config";
import { axiosInstance } from "services/axios/client";
import type {
  KnowledgeCollection,
  KnowledgeDoc,
  KnowledgeSearchHit,
  Page,
} from "services/api/types";

export type KnowledgeRole = "owner" | "editor" | "reader" | "none";

// The server serves (contracts/openapi/chat.yaml, tag `knowledge`) the collections you may read,
// one collection with its published documents, and sending a file in for a knowledge owner to
// decide on (ADR 0042), each document with how well it was read (`quality`, `toCheck`). Creating
// collections, adding documents straight away, asking for access and giving a collection to an
// assistant exist only in the mock API. Wherever the real backend answers (VITE_REAL_CHAT, or no
// mock at all), the screens hide them (DNR-06): nothing is shown that would only fail.
export const knowledgeEdits: boolean = mockEnabled && !realChat;

/** A day from the server's ISO time, in India's calendar; the mock's ready-made text as is. */
export const formatDay = (value: string | undefined): string => {
  if (value === undefined || !/^\d{4}-\d{2}-\d{2}T/.test(value)) return value ?? "";
  const at = new Date(value);
  if (Number.isNaN(at.getTime())) return value;
  return at.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
};

export interface KnowledgeSource {
  icon: string;
  name: string;
  path: string;
  schedule: string;
}

/** Collection as served by the list and detail endpoints. */
export interface KnowledgeItem extends KnowledgeCollection {
  role: KnowledgeRole;
  sources: KnowledgeSource[];
  usedBy: string[];
  /** Files waiting for this person's decision; `canReview` says whether they may decide. */
  reviewCount: number;
  canReview: boolean;
  mySuggestions: string[];
}

export interface KnowledgeDocItem extends KnowledgeDoc {
  /** Free text: "pp. 4, 9, 13 faded", "Personal data found: ...", "Suggested by ..." */
  note?: string;
}

export interface KnowledgeCreate {
  name: string;
  dept: string;
  sensitivity: "internal" | "restricted";
}

export const listKnowledge = async (): Promise<KnowledgeItem[]> =>
  (await axiosInstance.get<Page<KnowledgeItem>>("/knowledge")).data.items;

export const getKnowledge = async (id: string): Promise<KnowledgeItem> =>
  (await axiosInstance.get<KnowledgeItem>(`/knowledge/${id}`)).data;

export const createKnowledge = async (body: KnowledgeCreate): Promise<KnowledgeItem> =>
  (await axiosInstance.post<KnowledgeItem>("/knowledge", body)).data;

export const search = async (id: string, q: string): Promise<KnowledgeSearchHit[]> =>
  (await axiosInstance.get<{ hits: KnowledgeSearchHit[] }>(`/knowledge/${id}/search`, { params: { q } })).data.hits;

export const listDocs = async (id: string): Promise<KnowledgeDocItem[]> =>
  (await axiosInstance.get<Page<KnowledgeDocItem>>(`/knowledge/${id}/docs`)).data.items;

export const addDocs = async (id: string, names: string[], replaces?: string): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/docs`, { names, replaces });
};
export const addSampleDocs = async (id: string): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/docs`, { sample: true });
};
export const patchDoc = async (
  id: string,
  docId: string,
  patch: { status: "superseded" | "live" },
): Promise<void> => {
  await axiosInstance.patch(`/knowledge/${id}/docs/${docId}`, patch);
};
export const removeDoc = async (id: string, docId: string): Promise<void> => {
  await axiosInstance.delete(`/knowledge/${id}/docs/${docId}`);
};
/** Send a file in for a collection. The server reads the reason only when it comes first. */
export const suggestDoc = async (id: string, file: File, reason: string): Promise<KnowledgeDocItem> => {
  const form = new FormData();
  if (reason.trim() !== "") form.append("reason", reason.trim());
  form.append("file", file);
  const res = await axiosInstance.post<KnowledgeDocItem>(`/knowledge/${id}/docs:suggest`, form, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return res.data;
};

/** The waiting file itself, to look at before deciding. */
export const suggestionContent = async (id: string, did: string): Promise<Blob> =>
  (await axiosInstance.get<Blob>(`/knowledge/${id}/review/${did}/content`, { responseType: "blob" })).data;

export const review = async (
  id: string,
  did: string,
  body: { decision: "approve" | "reject" },
): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/review/${did}`, body);
};
export const requestAccess = async (id: string, reason: string): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/access-requests`, { reason });
};
