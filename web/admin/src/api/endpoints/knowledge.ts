// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Knowledge endpoints. Layer: vault (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  CollectionCreate,
  CollectionDetail,
  CollectionRow,
  CollectionUpdate,
  CollectionWizard,
  CollectionsView,
  DocumentAction,
  DocumentsUpload,
  DriveConnect,
  GapsRow,
  KnowledgeSourceConnect,
  KnowledgeSourcesView,
  QualityAction,
  RetrievalSettings,
  RetrievalSummary,
  RetrievalTestResult,
  SensitiveRow,
  SensitiveSettings,
  SensitiveSummary,
  SourceAdd,
  SourceTest,
  SourceTestResult,
  SourceUpdate,
} from "../types/knowledge";

export const listGaps = defineEndpoint<ListResponse<GapsRow>>({
  id: "knowledge.listGaps",
  method: "GET",
  path: "/admin/v1/knowledge/gaps",
  layer: "lens",
  kind: "list",
  summary: 'Rows of the "Content gaps" table on Knowledge › Content gaps.',
  response: "ListResponse<GapsRow>",
  mock: "knowledge/gaps.list.json",
  usedBy: ["/knowledge/gaps"],
});

export const exportAction = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.exportAction",
  method: "POST",
  path: "/admin/v1/knowledge/gaps/actions/export",
  layer: "lens",
  kind: "action",
  summary: '"Export" on Knowledge › Content gaps.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/gaps"],
});

export const assignGap = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "knowledge.assignGap",
  method: "POST",
  path: "/admin/v1/knowledge/gaps/{id}/actions/assign",
  layer: "lens",
  kind: "action",
  summary: '"Assign" on Knowledge › Content gaps (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/knowledge/gaps"],
});

export const getRetrievalSummary = defineEndpoint<RetrievalSummary>({
  id: "knowledge.getRetrievalSummary",
  method: "GET",
  path: "/admin/v1/knowledge/retrieval/summary",
  layer: "lens",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Knowledge › Search settings.",
  response: "RetrievalSummary",
  mock: "knowledge/retrieval.summary.json",
  usedBy: ["/knowledge/retrieval"],
});

export const updateRetrievalSettings = defineEndpoint<RetrievalSettings, Partial<RetrievalSettings>>({
  id: "knowledge.updateRetrievalSettings",
  method: "PATCH",
  path: "/admin/v1/knowledge/retrieval/settings",
  layer: "lens",
  kind: "update",
  summary: "Change one or more settings on Knowledge › Search settings. Send only the fields that changed.",
  response: "RetrievalSettings",
  request: "Partial<RetrievalSettings>",
  mock: "knowledge/retrieval.summary.json",
  usedBy: ["/knowledge/retrieval"],
});

export const testSave = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.testSave",
  method: "POST",
  path: "/admin/v1/knowledge/retrieval/actions/test-save",
  layer: "lens",
  kind: "action",
  summary: '"Test and save" on Knowledge › Search settings.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/retrieval"],
});

export const search = defineEndpoint<RetrievalTestResult, ActionRequest>({
  id: "knowledge.search",
  method: "POST",
  path: "/admin/v1/knowledge/retrieval/actions/search",
  layer: "lens",
  kind: "action",
  summary: '"Search" on Knowledge › Search settings: the passages a person would get, searched with their permissions.',
  response: "RetrievalTestResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/retrieval"],
});

export const getSensitiveSummary = defineEndpoint<SensitiveSummary>({
  id: "knowledge.getSensitiveSummary",
  method: "GET",
  path: "/admin/v1/knowledge/sensitive/summary",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Knowledge › Sensitive content.",
  response: "SensitiveSummary",
  mock: "knowledge/sensitive.summary.json",
  usedBy: ["/knowledge/sensitive"],
});

export const updateSensitiveSettings = defineEndpoint<SensitiveSettings, Partial<SensitiveSettings>>({
  id: "knowledge.updateSensitiveSettings",
  method: "PATCH",
  path: "/admin/v1/knowledge/sensitive/settings",
  layer: "vault",
  kind: "update",
  summary: "Change one or more settings on Knowledge › Sensitive content. Send only the fields that changed.",
  response: "SensitiveSettings",
  request: "Partial<SensitiveSettings>",
  mock: "knowledge/sensitive.summary.json",
  usedBy: ["/knowledge/sensitive"],
});

export const listSensitive = defineEndpoint<ListResponse<SensitiveRow>>({
  id: "knowledge.listSensitive",
  method: "GET",
  path: "/admin/v1/knowledge/sensitive",
  layer: "vault",
  kind: "list",
  summary: 'Rows of the "Sensitive content" table on Knowledge › Sensitive content.',
  response: "ListResponse<SensitiveRow>",
  mock: "knowledge/sensitive.list.json",
  usedBy: ["/knowledge/sensitive"],
});

export const scanNow = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.scanNow",
  method: "POST",
  path: "/admin/v1/knowledge/sensitive/actions/scan-now",
  layer: "vault",
  kind: "action",
  summary: '"Scan now" on Knowledge › Sensitive content.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/sensitive"],
});

export const listCollections = defineEndpoint<CollectionsView>({
  id: "knowledge.listCollections",
  method: "GET",
  path: "/admin/v1/collections",
  layer: "vault",
  kind: "list",
  summary: "Every collection, its owner, sources, refresh schedule and sync state.",
  response: "CollectionsView",
  usedBy: ["/knowledge/collections"],
});

export const getCollectionWizard = defineEndpoint<CollectionWizard>({
  id: "knowledge.getCollectionWizard",
  method: "GET",
  path: "/admin/v1/collections/wizard",
  layer: "vault",
  kind: "get",
  summary: "What the new-collection wizard offers: source types and their connectors, owners, groups and reading choices.",
  response: "CollectionWizard",
  usedBy: ["/knowledge/new"],
});

export const testCollectionSource = defineEndpoint<SourceTestResult, SourceTest>({
  id: "knowledge.testCollectionSource",
  method: "POST",
  path: "/admin/v1/collections/source-tests",
  layer: "vault",
  kind: "action",
  summary: "Check that Utinix can read a source before it is added. Read-only.",
  response: "SourceTestResult",
  request: "SourceTest",
  usedBy: ["/knowledge/new"],
});

export const connectGoogleDrive = defineEndpoint<ActionResult, DriveConnect>({
  id: "knowledge.connectGoogleDrive",
  method: "POST",
  path: "/admin/v1/connectors/google-drive/actions/connect",
  layer: "vault",
  kind: "action",
  summary: "Connect Google Drive for the organisation, read-only. Done once by an admin.",
  response: "ActionResult",
  request: "DriveConnect",
  usedBy: ["/knowledge/new"],
});

export const createCollection = defineEndpoint<CollectionRow, CollectionCreate>({
  id: "knowledge.createCollection",
  method: "POST",
  path: "/admin/v1/collections",
  layer: "vault",
  kind: "action",
  summary: "Create a collection with its sources, access and reading choices, and start the first read.",
  response: "CollectionRow",
  request: "CollectionCreate",
  usedBy: ["/knowledge/new"],
});

export const getCollection = defineEndpoint<CollectionDetail, undefined, { collectionId: string }>({
  id: "knowledge.getCollection",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}",
  layer: "vault",
  kind: "get",
  summary: "One collection: first-read progress, sources, documents, reading quality, syncs, access and settings.",
  response: "CollectionDetail",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id"],
});

export const updateCollection = defineEndpoint<ActionResult, CollectionUpdate, { collectionId: string }>({
  id: "knowledge.updateCollection",
  method: "PATCH",
  path: "/admin/v1/collections/{collectionId}",
  layer: "vault",
  kind: "update",
  summary: "Change who can find a collection's documents, its personal-data rule, reading profile or refresh.",
  response: "ActionResult",
  request: "CollectionUpdate",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/access", "/collection/:id/settings"],
});

export const deleteCollection = defineEndpoint<ActionResult, undefined, { collectionId: string }>({
  id: "knowledge.deleteCollection",
  method: "DELETE",
  path: "/admin/v1/collections/{collectionId}",
  layer: "vault",
  kind: "action",
  summary: "Remove all copies and passages from Utinix. Nothing is deleted at the sources.",
  response: "ActionResult",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/settings"],
});

export const syncCollection = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncCollection",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/actions/sync",
  layer: "vault",
  kind: "action",
  summary: "Sync every source of a collection now.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id"],
});

export const uploadDocuments = defineEndpoint<ActionResult, DocumentsUpload, { collectionId: string }>({
  id: "knowledge.uploadDocuments",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/documents",
  layer: "vault",
  kind: "action",
  summary: "Upload files; each is read, checked and indexed.",
  response: "ActionResult",
  request: "DocumentsUpload",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id"],
});

export const documentAction = defineEndpoint<ActionResult, DocumentAction, { collectionId: string; docIndex: string }>({
  id: "knowledge.documentAction",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/documents/{docIndex}/actions",
  layer: "vault",
  kind: "action",
  summary: "Approve, reject, mask and index, mark superseded, or re-read a document.",
  response: "ActionResult",
  request: "DocumentAction",
  pathParams: ["collectionId", "docIndex"],
  usedBy: ["/collection/:id/documents"],
});

export const addCollectionSource = defineEndpoint<ActionResult, SourceAdd, { collectionId: string }>({
  id: "knowledge.addCollectionSource",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/sources",
  layer: "vault",
  kind: "action",
  summary: "Add a source to a collection and read its files.",
  response: "ActionResult",
  request: "SourceAdd",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/sources"],
});

export const updateCollectionSource = defineEndpoint<ActionResult, SourceUpdate, { collectionId: string; sourceIndex: string }>({
  id: "knowledge.updateCollectionSource",
  method: "PATCH",
  path: "/admin/v1/collections/{collectionId}/sources/{sourceIndex}",
  layer: "vault",
  kind: "update",
  summary: "Change a source's location or refresh, or pause and resume its syncing.",
  response: "ActionResult",
  request: "SourceUpdate",
  pathParams: ["collectionId", "sourceIndex"],
  usedBy: ["/collection/:id/sources"],
});

export const syncCollectionSource = defineEndpoint<ActionResult, ActionRequest, { collectionId: string; sourceIndex: string }>({
  id: "knowledge.syncCollectionSource",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/sources/{sourceIndex}/actions/sync",
  layer: "vault",
  kind: "action",
  summary: "Sync one source now.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId", "sourceIndex"],
  usedBy: ["/collection/:id/sources"],
});

export const removeCollectionSource = defineEndpoint<ActionResult, undefined, { collectionId: string; sourceIndex: string }>({
  id: "knowledge.removeCollectionSource",
  method: "DELETE",
  path: "/admin/v1/collections/{collectionId}/sources/{sourceIndex}",
  layer: "vault",
  kind: "action",
  summary: "Remove a source; its documents leave the collection at the next sync.",
  response: "ActionResult",
  pathParams: ["collectionId", "sourceIndex"],
  usedBy: ["/collection/:id/sources"],
});

export const qualityAction = defineEndpoint<ActionResult, QualityAction, { collectionId: string; itemIndex: string }>({
  id: "knowledge.qualityAction",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/quality/{itemIndex}/actions",
  layer: "vault",
  kind: "action",
  summary: "Accept a hard-to-read page as it is, or ask for a re-scan or re-read.",
  response: "ActionResult",
  request: "QualityAction",
  pathParams: ["collectionId", "itemIndex"],
  usedBy: ["/collection/:id/quality"],
});


// ---------- knowledge sources ----------

export const listKnowledgeSources = defineEndpoint<KnowledgeSourcesView>({
  id: "knowledge.listKnowledgeSources",
  method: "GET",
  path: "/admin/v1/knowledge/sources",
  layer: "vault",
  kind: "list",
  summary: "The systems collections copy documents from, the read-only account each is read with, and the collections using it.",
  response: "KnowledgeSourcesView",
  usedBy: ["/knowledge/sources", "/knowledge/new"],
});

export const testKnowledgeSource = defineEndpoint<SourceTestResult, KnowledgeSourceConnect, { kind: string }>({
  id: "knowledge.testKnowledgeSource",
  method: "POST",
  path: "/admin/v1/knowledge/sources/{kind}/actions/test",
  layer: "vault",
  kind: "action",
  summary: "Test read-only access with the given account, or with the saved one. Nothing is saved.",
  response: "SourceTestResult",
  request: "KnowledgeSourceConnect",
  pathParams: ["kind"],
  usedBy: ["/knowledge/sources"],
});

export const connectKnowledgeSource = defineEndpoint<ActionResult, KnowledgeSourceConnect, { kind: string }>({
  id: "knowledge.connectKnowledgeSource",
  method: "PUT",
  path: "/admin/v1/knowledge/sources/{kind}",
  layer: "vault",
  kind: "update",
  summary: "Connect a source system, or change its sign-in, after a successful test. The secret goes to the secrets vault.",
  response: "ActionResult",
  request: "KnowledgeSourceConnect",
  pathParams: ["kind"],
  usedBy: ["/knowledge/sources"],
});

export const disconnectKnowledgeSource = defineEndpoint<ActionResult, undefined, { kind: string }>({
  id: "knowledge.disconnectKnowledgeSource",
  method: "DELETE",
  path: "/admin/v1/knowledge/sources/{kind}",
  layer: "vault",
  kind: "action",
  summary: "Disconnect a source system. Its collections stop syncing; documents already copied stay searchable.",
  response: "ActionResult",
  pathParams: ["kind"],
  usedBy: ["/knowledge/sources"],
});
