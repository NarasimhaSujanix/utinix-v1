import { axiosInstance } from "services/axios/client";
import type { IngestionStage } from "components/sections/assistants/IngestionStageChip";
import type { AssistantCardData } from "components/sections/assistants/AssistantCard";

// Wire types for the Assistants endpoints. One shape per endpoint:
//   GET  /assistants              -> { items: AssistantCardData[] }  (query: dept, scope, q)
//   GET  /assistants/:id          -> AssistantDetail
export interface AssistantPerson {
  id: string;
  name: string;
  email?: string;
}
export interface AssistantDocDto {
  id: string;
  name: string;
  size: string;
  pages: number;
  by: string;
  effective: string;
  stage: IngestionStage;
  note?: string;
}
export interface AssistantQaDto {
  id: string;
  q: string;
  a: string;
}
export interface AssistantCollectionDto {
  id: string;
  name: string;
  on: boolean;
}
export interface AssistantToolDto {
  key: string;
  tool: string;
  system: string;
  action: "read" | "write";
  allowedByIt: boolean;
  on: boolean;
}
export interface AssistantTestDto {
  id: string;
  question: string;
  goodAnswer: string;
  result: "pass" | "fail" | "running" | null;
}
export interface AssistantVersionDto {
  ver: number;
  at: string;
  by: string;
  summary: string;
  status: "draft" | "live" | "superseded" | "pendingApproval";
}
export interface AssistantGap {
  question: string;
  asked: number;
  last: string;
}
export interface AssistantFeedback {
  user: string;
  thumb: "up" | "down";
  question: string;
  note?: string;
  date: string;
}
export interface AssistantDetail extends AssistantCardData {
  ver: number;
  canEdit: boolean;
  ownerName: string;
  know: string;
  toolsText: string;
  instructions: string;
  welcome: string;
  starters: string[];
  length: "short" | "medium" | "long";
  languages: string[];
  kpis: Array<{ label: string; value: string }>;
  gaps: AssistantGap[];
  feedback: AssistantFeedback[];
  knowledgeSummary: string;
  recentChanges: Array<{ at: string; by: string; summary: string }>;
  docs: AssistantDocDto[];
  qa: AssistantQaDto[];
  collections: AssistantCollectionDto[];
  tools: AssistantToolDto[];
  tests: AssistantTestDto[];
  passPct: number;
  threshold: number;
  owner: AssistantPerson;
  editors: AssistantPerson[];
  candidates: AssistantPerson[];
  groups: string[];
  versions: AssistantVersionDto[];
  draftChanges: string[];
}
export interface AssistantSetupPatch {
  name?: string;
  desc?: string;
  instructions?: string;
  welcome?: string;
  starters?: string[];
  length?: "short" | "medium" | "long";
  languages?: string[];
}
export interface AssistantCreateBody {
  name: string;
  desc?: string;
  instructions?: string;
  collections?: string[];
  tools?: string[];
  publishScope?: "me" | "request";
}
export interface ReleaseGateDto {
  passPct: number;
  testsTotal: number;
  testsPassed: number;
  leaks: number;
  permChecks: number;
  threshold: number;
}
export interface PublishOutcome {
  liveVersion: number;
  pendingApproval: boolean;
}

export interface ListAssistantsParams {
  dept?: string;
  q?: string;
  scope?: "all" | "mine" | "owned";
}
export const listAssistants = async (
  params: ListAssistantsParams = {},
): Promise<{ items: AssistantCardData[] }> =>
  (await axiosInstance.get<{ items: AssistantCardData[] }>("/assistants", { params })).data;

export const getAssistant = async (id: string): Promise<AssistantDetail> =>
  (await axiosInstance.get<AssistantDetail>(`/assistants/${id}`)).data;

export const createAssistant = async (body: AssistantCreateBody): Promise<AssistantCardData> =>
  (await axiosInstance.post<AssistantCardData>("/assistants", body)).data;

export const saveSetup = async (id: string, patch: AssistantSetupPatch): Promise<void> => {
  await axiosInstance.patch(`/assistants/${id}`, patch);
};

export const duplicateAssistant = async (id: string): Promise<AssistantCardData> =>
  (await axiosInstance.post<AssistantCardData>(`/assistants/${id}/duplicate`)).data;

export const requestPublish = async (id: string): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/request-publish`);
};

export const releaseCheck = async (id: string): Promise<ReleaseGateDto> =>
  (await axiosInstance.post<ReleaseGateDto>(`/assistants/${id}/release-check`)).data;

export const publishAssistant = async (id: string, comment: string): Promise<PublishOutcome> =>
  (await axiosInstance.post<PublishOutcome>(`/assistants/${id}/publish`, { comment })).data;

export const restoreVersion = async (id: string, ver: number): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/restore`, { ver });
};

export const addTest = async (id: string, body: { question: string; goodAnswer: string }): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/tests`, body);
};
export const deleteTest = async (id: string, testId: string): Promise<void> => {
  await axiosInstance.delete(`/assistants/${id}/tests/${testId}`);
};
export const runTests = async (id: string): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/tests/run`);
};

export const addQa = async (id: string, body: { q: string; a: string }): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/qa`, body);
};
export const linkCollection = async (id: string, collectionId: string): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/collections`, { collectionId });
};
export const toggleCollection = async (id: string, collectionId: string, on: boolean): Promise<void> => {
  await axiosInstance.patch(`/assistants/${id}/collections/${collectionId}`, { on });
};

export const uploadDoc = async (id: string, file: File): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/docs`, { name: file.name, size: file.size });
};
export const deleteDoc = async (id: string, docId: string): Promise<void> => {
  await axiosInstance.delete(`/assistants/${id}/docs/${docId}`);
};
export const maskDoc = async (id: string, docId: string): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/docs/${docId}/mask`);
};

export const toggleTool = async (id: string, key: string, on: boolean): Promise<void> => {
  await axiosInstance.patch(`/assistants/${id}/tools/${key}`, { on });
};
export const requestTool = async (id: string, key: string): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/tools/${key}/request`);
};

export const addEditor = async (id: string, userId: string): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/editors`, { userId });
};
export const removeEditor = async (id: string, userId: string): Promise<void> => {
  await axiosInstance.delete(`/assistants/${id}/editors/${userId}`);
};
export const requestMoreAccess = async (id: string): Promise<void> => {
  await axiosInstance.post(`/assistants/${id}/request-access`);
};
