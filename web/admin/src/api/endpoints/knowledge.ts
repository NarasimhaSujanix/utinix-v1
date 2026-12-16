// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Knowledge endpoints. Layer: vault (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  CollectionAccessSettings,
  CollectionAccessView,
  CollectionDocumentsRow,
  CollectionDocumentsSettings,
  CollectionDocumentsView,
  CollectionKindDocumentRow,
  CollectionOverviewView,
  CollectionPagesThatNeedAttentionRow,
  CollectionQualityView,
  CollectionSettingsSettings,
  CollectionSettingsView,
  CollectionSourcesView,
  CollectionSyncsRow,
  CollectionSyncsView,
  CollectionWaitingReviewRow,
  CollectionsRow,
  CollectionsSummary,
  GapsRow,
  NewSettings,
  NewSummary,
  RetrievalSettings,
  RetrievalSummary,
  SensitiveRow,
  SensitiveSettings,
  SensitiveSummary,
} from "../types/knowledge";

export const getCollectionsSummary = defineEndpoint<CollectionsSummary>({
  id: "knowledge.getCollectionsSummary",
  method: "GET",
  path: "/admin/v1/knowledge/collections/summary",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Knowledge › Collections.",
  response: "CollectionsSummary",
  mock: "knowledge/collections.summary.json",
  usedBy: ["/knowledge/collections"],
});

export const listCollections = defineEndpoint<ListResponse<CollectionsRow>>({
  id: "knowledge.listCollections",
  method: "GET",
  path: "/admin/v1/knowledge/collections",
  layer: "vault",
  kind: "list",
  summary: 'Rows of the "Collections" table on Knowledge › Collections.',
  response: "ListResponse<CollectionsRow>",
  mock: "knowledge/collections.list.json",
  usedBy: ["/knowledge/collections"],
});

export const createCollection = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.createCollection",
  method: "POST",
  path: "/admin/v1/knowledge/collections/actions/new-collection",
  layer: "vault",
  kind: "action",
  summary: '"New collection" on Knowledge › Collections.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/collections"],
});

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

export const search = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.search",
  method: "POST",
  path: "/admin/v1/knowledge/retrieval/actions/search",
  layer: "lens",
  kind: "action",
  summary: '"Search" on Knowledge › Search settings.',
  response: "ActionResult",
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

export const getNewSummary = defineEndpoint<NewSummary>({
  id: "knowledge.getNewSummary",
  method: "GET",
  path: "/admin/v1/knowledge/new/summary",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Knowledge › new.",
  response: "NewSummary",
  mock: "knowledge/new.summary.json",
  usedBy: ["/knowledge/new"],
});

export const updateNewSettings = defineEndpoint<NewSettings, Partial<NewSettings>>({
  id: "knowledge.updateNewSettings",
  method: "PATCH",
  path: "/admin/v1/knowledge/new/settings",
  layer: "vault",
  kind: "update",
  summary: "Change one or more settings on Knowledge › new. Send only the fields that changed.",
  response: "NewSettings",
  request: "Partial<NewSettings>",
  mock: "knowledge/new.summary.json",
  usedBy: ["/knowledge/new"],
});

export const cancel = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.cancel",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/cancel",
  layer: "vault",
  kind: "action",
  summary: '"Cancel" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const n1Basics = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.n1Basics",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/1-basics",
  layer: "vault",
  kind: "action",
  summary: '"1 Basics" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const n2Sources = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.n2Sources",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/2-sources",
  layer: "vault",
  kind: "action",
  summary: '"2 Sources" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const n3Include = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.n3Include",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/3-include",
  layer: "vault",
  kind: "action",
  summary: '"3 What to include" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const n4Access = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.n4Access",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/4-access",
  layer: "vault",
  kind: "action",
  summary: '"4 Access" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const n5ReadingRefresh = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.n5ReadingRefresh",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/5-reading-refresh",
  layer: "vault",
  kind: "action",
  summary: '"5 Reading & refresh" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const n6Review = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.n6Review",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/6-review",
  layer: "vault",
  kind: "action",
  summary: '"6 Review" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const nextSources = defineEndpoint<ActionResult, ActionRequest>({
  id: "knowledge.nextSources",
  method: "POST",
  path: "/admin/v1/knowledge/new/actions/next-sources",
  layer: "vault",
  kind: "action",
  summary: '"Next: Sources" on Knowledge › new.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/knowledge/new"],
});

export const getCollectionOverview = defineEndpoint<CollectionOverviewView, undefined, { collectionId: string }>({
  id: "knowledge.getCollectionOverview",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Collection › overview.",
  response: "CollectionOverviewView",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-overview.summary.json",
  usedBy: ["/collection/:id"],
});

export const listCollectionWaitingReview = defineEndpoint<
  ListResponse<CollectionWaitingReviewRow>,
  undefined,
  { collectionId: string }
>({
  id: "knowledge.listCollectionWaitingReview",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/waiting-review",
  layer: "vault",
  kind: "list",
  summary: 'Rows of the "Waiting for review" table on Collection › overview.',
  response: "ListResponse<CollectionWaitingReviewRow>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-overview.waiting-review.json",
  usedBy: ["/collection/:id"],
});

export const syncNow = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncNow",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/actions/sync-now",
  layer: "vault",
  kind: "action",
  summary: '"Sync now" on Collection › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id"],
});

export const addDocuments = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addDocuments",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/actions/add-documents",
  layer: "vault",
  kind: "action",
  summary: '"Add documents" on Collection › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id"],
});

export const sync = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.sync",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/actions/sync",
  layer: "vault",
  kind: "action",
  summary: '"Sync" on Collection › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id"],
});

export const uploadFiles = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.uploadFiles",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/actions/upload-files",
  layer: "vault",
  kind: "action",
  summary: '"Upload files" on Collection › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id"],
});

export const rejectWaitingReview = defineEndpoint<ActionResult, ActionRequest, { collectionId: string; id: string }>({
  id: "knowledge.rejectWaitingReview",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/waiting-review/{id}/actions/reject",
  layer: "vault",
  kind: "action",
  summary: '"Reject" on Collection › overview (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId", "id"],
  usedBy: ["/collection/:id"],
});

export const approveWaitingReview = defineEndpoint<ActionResult, ActionRequest, { collectionId: string; id: string }>({
  id: "knowledge.approveWaitingReview",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/waiting-review/{id}/actions/approve",
  layer: "vault",
  kind: "action",
  summary: '"Approve" on Collection › overview (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId", "id"],
  usedBy: ["/collection/:id"],
});

export const maskIndexWaitingReview = defineEndpoint<ActionResult, ActionRequest, { collectionId: string; id: string }>(
  {
    id: "knowledge.maskIndexWaitingReview",
    method: "POST",
    path: "/admin/v1/collections/{collectionId}/waiting-review/{id}/actions/mask-index",
    layer: "vault",
    kind: "action",
    summary: '"Mask and index" on Collection › overview (one row).',
    response: "ActionResult",
    request: "ActionRequest",
    pathParams: ["collectionId", "id"],
    usedBy: ["/collection/:id"],
  },
);

export const getCollectionDocuments = defineEndpoint<CollectionDocumentsView, undefined, { collectionId: string }>({
  id: "knowledge.getCollectionDocuments",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/documents",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Collection › documents.",
  response: "CollectionDocumentsView",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-documents.summary.json",
  usedBy: ["/collection/:id/documents"],
});

export const updateCollectionSettings = defineEndpoint<
  CollectionDocumentsSettings,
  Partial<CollectionDocumentsSettings>,
  { collectionId: string }
>({
  id: "knowledge.updateCollectionSettings",
  method: "PATCH",
  path: "/admin/v1/collections/{collectionId}/documents/settings",
  layer: "vault",
  kind: "update",
  summary: "Change one or more settings on Collection › documents. Send only the fields that changed.",
  response: "CollectionDocumentsSettings",
  request: "Partial<CollectionDocumentsSettings>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-documents.summary.json",
  usedBy: ["/collection/:id/documents"],
});

export const listCollectionDocuments = defineEndpoint<
  ListResponse<CollectionDocumentsRow>,
  undefined,
  { collectionId: string }
>({
  id: "knowledge.listCollectionDocuments",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/documents/documents",
  layer: "vault",
  kind: "list",
  summary: 'Rows of the "collection-documents" table on Collection › documents.',
  response: "ListResponse<CollectionDocumentsRow>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-documents.documents.json",
  usedBy: ["/collection/:id/documents"],
});

export const syncNow2 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncNow2",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/documents/actions/sync-now",
  layer: "vault",
  kind: "action",
  summary: '"Sync now" on Collection › documents.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/documents"],
});

export const addDocuments2 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addDocuments2",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/documents/actions/add-documents",
  layer: "vault",
  kind: "action",
  summary: '"Add documents" on Collection › documents.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/documents"],
});

export const uploadFiles2 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.uploadFiles2",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/documents/actions/upload-files",
  layer: "vault",
  kind: "action",
  summary: '"Upload files" on Collection › documents.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/documents"],
});

export const getCollectionSources = defineEndpoint<CollectionSourcesView, undefined, { collectionId: string }>({
  id: "knowledge.getCollectionSources",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/sources",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Collection › sources.",
  response: "CollectionSourcesView",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-sources.summary.json",
  usedBy: ["/collection/:id/sources"],
});

export const syncNow3 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncNow3",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/sources/actions/sync-now",
  layer: "vault",
  kind: "action",
  summary: '"Sync now" on Collection › sources.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/sources"],
});

export const addDocuments3 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addDocuments3",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/sources/actions/add-documents",
  layer: "vault",
  kind: "action",
  summary: '"Add documents" on Collection › sources.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/sources"],
});

export const sync2 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.sync2",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/sources/actions/sync",
  layer: "vault",
  kind: "action",
  summary: '"Sync" on Collection › sources.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/sources"],
});

export const addSource = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addSource",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/sources/actions/add-source",
  layer: "vault",
  kind: "action",
  summary: '"Add a source" on Collection › sources.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/sources"],
});

export const getCollectionQuality = defineEndpoint<CollectionQualityView, undefined, { collectionId: string }>({
  id: "knowledge.getCollectionQuality",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/quality",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Collection › quality.",
  response: "CollectionQualityView",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-quality.summary.json",
  usedBy: ["/collection/:id/quality"],
});

export const listCollectionPagesThatNeed = defineEndpoint<
  ListResponse<CollectionPagesThatNeedAttentionRow>,
  undefined,
  { collectionId: string }
>({
  id: "knowledge.listCollectionPagesThatNeed",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/quality/pages-that-need-attention",
  layer: "vault",
  kind: "list",
  summary: 'Rows of the "Pages that need attention" table on Collection › quality.',
  response: "ListResponse<CollectionPagesThatNeedAttentionRow>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-quality.pages-that-need-attention.json",
  usedBy: ["/collection/:id/quality"],
});

export const listCollectionKindDocument = defineEndpoint<
  ListResponse<CollectionKindDocumentRow>,
  undefined,
  { collectionId: string }
>({
  id: "knowledge.listCollectionKindDocument",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/quality/kind-document",
  layer: "vault",
  kind: "list",
  summary: 'Rows of the "By kind of document" table on Collection › quality.',
  response: "ListResponse<CollectionKindDocumentRow>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-quality.kind-document.json",
  usedBy: ["/collection/:id/quality"],
});

export const syncNow4 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncNow4",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/quality/actions/sync-now",
  layer: "vault",
  kind: "action",
  summary: '"Sync now" on Collection › quality.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/quality"],
});

export const addDocuments4 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addDocuments4",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/quality/actions/add-documents",
  layer: "vault",
  kind: "action",
  summary: '"Add documents" on Collection › quality.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/quality"],
});

export const acceptPagesThatNeedAttention = defineEndpoint<
  ActionResult,
  ActionRequest,
  { collectionId: string; id: string }
>({
  id: "knowledge.acceptPagesThatNeedAttention",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/quality/pages-that-need-attention/{id}/actions/accept",
  layer: "vault",
  kind: "action",
  summary: '"Accept as is" on Collection › quality (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId", "id"],
  usedBy: ["/collection/:id/quality"],
});

export const askReScanPagesThatNeedAttention = defineEndpoint<
  ActionResult,
  ActionRequest,
  { collectionId: string; id: string }
>({
  id: "knowledge.askReScanPagesThatNeedAttention",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/quality/pages-that-need-attention/{id}/actions/ask-re-scan",
  layer: "vault",
  kind: "action",
  summary: '"Ask for a re-scan" on Collection › quality (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId", "id"],
  usedBy: ["/collection/:id/quality"],
});

export const reReadTablePagesThatNeedAttention = defineEndpoint<
  ActionResult,
  ActionRequest,
  { collectionId: string; id: string }
>({
  id: "knowledge.reReadTablePagesThatNeedAttention",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/quality/pages-that-need-attention/{id}/actions/re-read-table",
  layer: "vault",
  kind: "action",
  summary: '"Re-read as table" on Collection › quality (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId", "id"],
  usedBy: ["/collection/:id/quality"],
});

export const reReadPagesThatNeedAttention = defineEndpoint<
  ActionResult,
  ActionRequest,
  { collectionId: string; id: string }
>({
  id: "knowledge.reReadPagesThatNeedAttention",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/quality/pages-that-need-attention/{id}/actions/re-read",
  layer: "vault",
  kind: "action",
  summary: '"Re-read" on Collection › quality (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId", "id"],
  usedBy: ["/collection/:id/quality"],
});

export const getCollectionSyncs = defineEndpoint<CollectionSyncsView, undefined, { collectionId: string }>({
  id: "knowledge.getCollectionSyncs",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/syncs",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Collection › syncs.",
  response: "CollectionSyncsView",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-syncs.summary.json",
  usedBy: ["/collection/:id/syncs"],
});

export const listCollectionSyncs = defineEndpoint<
  ListResponse<CollectionSyncsRow>,
  undefined,
  { collectionId: string }
>({
  id: "knowledge.listCollectionSyncs",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/syncs/syncs",
  layer: "vault",
  kind: "list",
  summary: 'Rows of the "collection-syncs" table on Collection › syncs.',
  response: "ListResponse<CollectionSyncsRow>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-syncs.syncs.json",
  usedBy: ["/collection/:id/syncs"],
});

export const syncNow5 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncNow5",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/syncs/actions/sync-now",
  layer: "vault",
  kind: "action",
  summary: '"Sync now" on Collection › syncs.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/syncs"],
});

export const addDocuments5 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addDocuments5",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/syncs/actions/add-documents",
  layer: "vault",
  kind: "action",
  summary: '"Add documents" on Collection › syncs.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/syncs"],
});

export const getCollectionAccess = defineEndpoint<CollectionAccessView, undefined, { collectionId: string }>({
  id: "knowledge.getCollectionAccess",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/access",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Collection › access.",
  response: "CollectionAccessView",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-access.summary.json",
  usedBy: ["/collection/:id/access"],
});

export const updateCollectionSettings2 = defineEndpoint<
  CollectionAccessSettings,
  Partial<CollectionAccessSettings>,
  { collectionId: string }
>({
  id: "knowledge.updateCollectionSettings2",
  method: "PATCH",
  path: "/admin/v1/collections/{collectionId}/access/settings",
  layer: "vault",
  kind: "update",
  summary: "Change one or more settings on Collection › access. Send only the fields that changed.",
  response: "CollectionAccessSettings",
  request: "Partial<CollectionAccessSettings>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-access.summary.json",
  usedBy: ["/collection/:id/access"],
});

export const syncNow6 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncNow6",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/access/actions/sync-now",
  layer: "vault",
  kind: "action",
  summary: '"Sync now" on Collection › access.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/access"],
});

export const addDocuments6 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addDocuments6",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/access/actions/add-documents",
  layer: "vault",
  kind: "action",
  summary: '"Add documents" on Collection › access.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/access"],
});

export const addGroup = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addGroup",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/access/actions/add-group",
  layer: "vault",
  kind: "action",
  summary: '"Add group" on Collection › access.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/access"],
});

export const getCollectionSettings = defineEndpoint<CollectionSettingsView, undefined, { collectionId: string }>({
  id: "knowledge.getCollectionSettings",
  method: "GET",
  path: "/admin/v1/collections/{collectionId}/settings",
  layer: "vault",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Collection › settings.",
  response: "CollectionSettingsView",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-settings.summary.json",
  usedBy: ["/collection/:id/settings"],
});

export const updateCollectionSettings3 = defineEndpoint<
  CollectionSettingsSettings,
  Partial<CollectionSettingsSettings>,
  { collectionId: string }
>({
  id: "knowledge.updateCollectionSettings3",
  method: "PATCH",
  path: "/admin/v1/collections/{collectionId}/settings/settings",
  layer: "vault",
  kind: "update",
  summary: "Change one or more settings on Collection › settings. Send only the fields that changed.",
  response: "CollectionSettingsSettings",
  request: "Partial<CollectionSettingsSettings>",
  pathParams: ["collectionId"],
  mock: "knowledge/collection-settings.summary.json",
  usedBy: ["/collection/:id/settings"],
});

export const syncNow7 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.syncNow7",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/settings/actions/sync-now",
  layer: "vault",
  kind: "action",
  summary: '"Sync now" on Collection › settings.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/settings"],
});

export const addDocuments7 = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.addDocuments7",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/settings/actions/add-documents",
  layer: "vault",
  kind: "action",
  summary: '"Add documents" on Collection › settings.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/settings"],
});

export const deleteCollection = defineEndpoint<ActionResult, ActionRequest, { collectionId: string }>({
  id: "knowledge.deleteCollection",
  method: "POST",
  path: "/admin/v1/collections/{collectionId}/settings/actions/delete-collection",
  layer: "vault",
  kind: "action",
  summary: '"Delete collection" on Collection › settings.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["collectionId"],
  usedBy: ["/collection/:id/settings"],
});
