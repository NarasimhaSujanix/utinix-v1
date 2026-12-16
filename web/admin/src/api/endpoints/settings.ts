// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Settings endpoints. Layer: converse-admin (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  ApiRow,
  ApiSummary,
  BannersRow,
  BrandingSettings,
  BrandingSummary,
  DataSettings,
  DataSummary,
  EditionSummary,
  LegalHoldsRow,
  NotificationsRow,
  OrgSettings,
  OrgSummary,
  PersonalDataRequestsDpdpRow,
  RetentionRow,
} from "../types/settings";

export const getOrgSummary = defineEndpoint<OrgSummary>({
  id: "settings.getOrgSummary",
  method: "GET",
  path: "/admin/v1/settings/org/summary",
  layer: "converse-admin",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Settings › Organisation.",
  response: "OrgSummary",
  mock: "settings/org.summary.json",
  usedBy: ["/settings/org"],
});

export const updateOrgSettings = defineEndpoint<OrgSettings, Partial<OrgSettings>>({
  id: "settings.updateOrgSettings",
  method: "PATCH",
  path: "/admin/v1/settings/org/settings",
  layer: "converse-admin",
  kind: "update",
  summary: "Change one or more settings on Settings › Organisation. Send only the fields that changed.",
  response: "OrgSettings",
  request: "Partial<OrgSettings>",
  mock: "settings/org.summary.json",
  usedBy: ["/settings/org"],
});

export const save = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.save",
  method: "POST",
  path: "/admin/v1/settings/org/actions/save",
  layer: "converse-admin",
  kind: "action",
  summary: '"Save" on Settings › Organisation.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/org"],
});

export const getEditionSummary = defineEndpoint<EditionSummary>({
  id: "settings.getEditionSummary",
  method: "GET",
  path: "/admin/v1/settings/edition/summary",
  layer: "converse-admin",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Settings › Edition & support.",
  response: "EditionSummary",
  mock: "settings/edition.summary.json",
  usedBy: ["/settings/edition"],
});

export const contactSupport = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.contactSupport",
  method: "POST",
  path: "/admin/v1/settings/edition/actions/contact-support",
  layer: "converse-admin",
  kind: "action",
  summary: '"Contact support" on Settings › Edition & support.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/edition"],
});

export const askAboutSovereign = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.askAboutSovereign",
  method: "POST",
  path: "/admin/v1/settings/edition/actions/ask-about-sovereign",
  layer: "converse-admin",
  kind: "action",
  summary: '"Ask about Sovereign" on Settings › Edition & support.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/edition"],
});

export const getBrandingSummary = defineEndpoint<BrandingSummary>({
  id: "settings.getBrandingSummary",
  method: "GET",
  path: "/admin/v1/settings/branding/summary",
  layer: "converse-admin",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Settings › Branding & banners.",
  response: "BrandingSummary",
  mock: "settings/branding.summary.json",
  usedBy: ["/settings/branding"],
});

export const updateBrandingSettings = defineEndpoint<BrandingSettings, Partial<BrandingSettings>>({
  id: "settings.updateBrandingSettings",
  method: "PATCH",
  path: "/admin/v1/settings/branding/settings",
  layer: "converse-admin",
  kind: "update",
  summary: "Change one or more settings on Settings › Branding & banners. Send only the fields that changed.",
  response: "BrandingSettings",
  request: "Partial<BrandingSettings>",
  mock: "settings/branding.summary.json",
  usedBy: ["/settings/branding"],
});

export const listBanners = defineEndpoint<ListResponse<BannersRow>>({
  id: "settings.listBanners",
  method: "GET",
  path: "/admin/v1/settings/branding/banners",
  layer: "converse-admin",
  kind: "list",
  summary: 'Rows of the "Banners" table on Settings › Branding & banners.',
  response: "ListResponse<BannersRow>",
  mock: "settings/branding.banners.json",
  usedBy: ["/settings/branding"],
});

export const saveBranding = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.saveBranding",
  method: "POST",
  path: "/admin/v1/settings/branding/actions/save-branding",
  layer: "converse-admin",
  kind: "action",
  summary: '"Save branding" on Settings › Branding & banners.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/branding"],
});

export const createBanner = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.createBanner",
  method: "POST",
  path: "/admin/v1/settings/branding/actions/new-banner",
  layer: "converse-admin",
  kind: "action",
  summary: '"New banner" on Settings › Branding & banners.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/branding"],
});

export const getDataSummary = defineEndpoint<DataSummary>({
  id: "settings.getDataSummary",
  method: "GET",
  path: "/admin/v1/settings/data/summary",
  layer: "converse-admin",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Settings › Data & privacy.",
  response: "DataSummary",
  mock: "settings/data.summary.json",
  usedBy: ["/settings/data"],
});

export const updateDataSettings = defineEndpoint<DataSettings, Partial<DataSettings>>({
  id: "settings.updateDataSettings",
  method: "PATCH",
  path: "/admin/v1/settings/data/settings",
  layer: "converse-admin",
  kind: "update",
  summary: "Change one or more settings on Settings › Data & privacy. Send only the fields that changed.",
  response: "DataSettings",
  request: "Partial<DataSettings>",
  mock: "settings/data.summary.json",
  usedBy: ["/settings/data"],
});

export const listRetention = defineEndpoint<ListResponse<RetentionRow>>({
  id: "settings.listRetention",
  method: "GET",
  path: "/admin/v1/settings/data/retention",
  layer: "converse-admin",
  kind: "list",
  summary: 'Rows of the "Retention" table on Settings › Data & privacy.',
  response: "ListResponse<RetentionRow>",
  mock: "settings/data.retention.json",
  usedBy: ["/settings/data"],
});

export const updateRetention = defineEndpoint<RetentionRow, Partial<RetentionRow>, { id: string }>({
  id: "settings.updateRetention",
  method: "PATCH",
  path: "/admin/v1/settings/data/retention/{id}",
  layer: "converse-admin",
  kind: "update",
  summary: 'Change a row of the "Retention" table (the toggles and choices in its cells).',
  response: "RetentionRow",
  request: "Partial<RetentionRow>",
  pathParams: ["id"],
  mock: "settings/data.retention.json",
  usedBy: ["/settings/data"],
});

export const listLegalHolds = defineEndpoint<ListResponse<LegalHoldsRow>>({
  id: "settings.listLegalHolds",
  method: "GET",
  path: "/admin/v1/settings/data/legal-holds",
  layer: "converse-admin",
  kind: "list",
  summary: 'Rows of the "Legal holds" table on Settings › Data & privacy.',
  response: "ListResponse<LegalHoldsRow>",
  mock: "settings/data.legal-holds.json",
  usedBy: ["/settings/data"],
});

export const listPersonalDataRequestsDpdp = defineEndpoint<ListResponse<PersonalDataRequestsDpdpRow>>({
  id: "settings.listPersonalDataRequestsDpdp",
  method: "GET",
  path: "/admin/v1/settings/data/personal-data-requests-dpdp",
  layer: "converse-admin",
  kind: "list",
  summary: 'Rows of the "Personal data requests (DPDP)" table on Settings › Data & privacy.',
  response: "ListResponse<PersonalDataRequestsDpdpRow>",
  mock: "settings/data.personal-data-requests-dpdp.json",
  usedBy: ["/settings/data"],
});

export const createHold = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.createHold",
  method: "POST",
  path: "/admin/v1/settings/data/actions/new-hold",
  layer: "converse-admin",
  kind: "action",
  summary: '"New hold" on Settings › Data & privacy.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/data"],
});

export const requestSearch = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.requestSearch",
  method: "POST",
  path: "/admin/v1/settings/data/actions/request-search",
  layer: "converse-admin",
  kind: "action",
  summary: '"Request search" on Settings › Data & privacy.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/data"],
});

export const erasePersonData = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.erasePersonData",
  method: "POST",
  path: "/admin/v1/settings/data/actions/erase-person-data",
  layer: "converse-admin",
  kind: "action",
  summary: '"Erase a person’s data" on Settings › Data & privacy.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/data"],
});

export const listNotifications = defineEndpoint<ListResponse<NotificationsRow>>({
  id: "settings.listNotifications",
  method: "GET",
  path: "/admin/v1/settings/notifications",
  layer: "converse-admin",
  kind: "list",
  summary: 'Rows of the "Notifications" table on Settings › Notifications.',
  response: "ListResponse<NotificationsRow>",
  mock: "settings/notifications.list.json",
  usedBy: ["/settings/notifications"],
});

export const updateNotification = defineEndpoint<NotificationsRow, Partial<NotificationsRow>, { id: string }>({
  id: "settings.updateNotification",
  method: "PATCH",
  path: "/admin/v1/settings/notifications/{id}",
  layer: "converse-admin",
  kind: "update",
  summary: 'Change a row of the "Notifications" table (the toggles and choices in its cells).',
  response: "NotificationsRow",
  request: "Partial<NotificationsRow>",
  pathParams: ["id"],
  mock: "settings/notifications.list.json",
  usedBy: ["/settings/notifications"],
});

export const save2 = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.save2",
  method: "POST",
  path: "/admin/v1/settings/notifications/actions/save",
  layer: "converse-admin",
  kind: "action",
  summary: '"Save" on Settings › Notifications.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/notifications"],
});

export const getApiSummary = defineEndpoint<ApiSummary>({
  id: "settings.getApiSummary",
  method: "GET",
  path: "/admin/v1/settings/api/summary",
  layer: "converse-admin",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Settings › Admin API & webhooks.",
  response: "ApiSummary",
  mock: "settings/api.summary.json",
  usedBy: ["/settings/api"],
});

export const listApi = defineEndpoint<ListResponse<ApiRow>>({
  id: "settings.listApi",
  method: "GET",
  path: "/admin/v1/settings/api",
  layer: "converse-admin",
  kind: "list",
  summary: 'Rows of the "Admin API & webhooks" table on Settings › Admin API & webhooks.',
  response: "ListResponse<ApiRow>",
  mock: "settings/api.list.json",
  usedBy: ["/settings/api"],
});

export const addWebhook = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.addWebhook",
  method: "POST",
  path: "/admin/v1/settings/api/actions/add-webhook",
  layer: "converse-admin",
  kind: "action",
  summary: '"Add webhook" on Settings › Admin API & webhooks.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/api"],
});
