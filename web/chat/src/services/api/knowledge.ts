import { axiosInstance } from "services/axios/client";
import type {
  KnowledgeCollection,
  KnowledgeDoc,
  KnowledgeSearchHit,
  Page,
} from "services/api/types";

export type KnowledgeRole = "owner" | "editor" | "reader" | "none";

export interface KnowledgeSource {
  icon: string;
  name: string;
  path: string;
  schedule: string;
}

/** Collection as served by the list and detail endpoints. The optional fields are the mock API's
 *  until ADR 0036's later steps (suggesting, reviewing, sources) are built. */
export interface KnowledgeItem extends KnowledgeCollection {
  role: KnowledgeRole;
  sources?: KnowledgeSource[];
  usedBy?: string[];
  reviewCount?: number;
  mySuggestions?: string[];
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
  (await axiosInstance.get<KnowledgeItem[]>("/knowledge")).data;

export const getKnowledge = async (id: string): Promise<KnowledgeItem> =>
  (await axiosInstance.get<KnowledgeItem>(`/knowledge/${id}`)).data;

export const createKnowledge = async (body: KnowledgeCreate): Promise<KnowledgeItem> =>
  (await axiosInstance.post<KnowledgeItem>("/knowledge", body)).data;

export const search = async (id: string, q: string): Promise<KnowledgeSearchHit[]> =>
  (await axiosInstance.get<{ hits: KnowledgeSearchHit[] }>(`/knowledge/${id}/search`, { params: { q } })).data.hits;

export const listDocs = async (id: string): Promise<KnowledgeDocItem[]> =>
  (await axiosInstance.get<Page<KnowledgeDocItem>>(`/knowledge/${id}/docs`)).data.items;

/** Adds one file (chat.yaml addKnowledgeDoc). Resolves once it is stored and waits to be read. */
export const addDoc = async (id: string, file: File): Promise<void> => {
  const form = new FormData();
  form.append("file", file);
  await axiosInstance.post(`/knowledge/${id}/docs`, form, {
    headers: { "Content-Type": "multipart/form-data" },
  });
};
/** Mock API only, as the calls below: the server replaces a file when its name is added again. */
export const replaceDoc = async (id: string, name: string, replaces: string): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/docs`, { names: [name], replaces });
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
export const suggestDoc = async (id: string, name: string, reason: string): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/suggestions`, { name, reason });
};
export const listReview = async (id: string): Promise<KnowledgeDocItem[]> =>
  (await axiosInstance.get<Page<KnowledgeDocItem>>(`/knowledge/${id}/review`)).data.items;

export const review = async (
  id: string,
  did: string,
  body: { decision: "approve" | "reject"; comment?: string },
): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/review/${did}/${body.decision}`, {
    comment: body.comment,
  });
};
export const requestAccess = async (id: string, reason: string): Promise<void> => {
  await axiosInstance.post(`/knowledge/${id}/access-requests`, { reason });
};
