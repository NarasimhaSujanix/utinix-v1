// Settings endpoints (layer: converse-admin). Modelled on the utinix-admin mockup; owned by hand.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult, ListResponse } from "../types/common";
import type {
  ApiView,
  BannerCreate,
  BrandingSettings,
  BrandingView,
  DataView,
  EditionSummary,
  EraseRequest,
  HoldCreate,
  NotificationRow,
  NotificationUpdate,
  OrgSettings,
  OrgSummary,
  RetentionRow,
  RetentionUpdate,
  SearchRequest,
  SupportCase,
  WebhookCreate,
} from "../types/settings";

export const getOrgSummary = defineEndpoint<OrgSummary>({
  id: "settings.getOrgSummary",
  method: "GET",
  path: "/admin/v1/settings/org",
  layer: "converse-admin",
  kind: "get",
  summary: "Organisation name, workspace address, default language and time zone.",
  response: "OrgSummary",
  usedBy: ["/settings/org"],
});

export const updateOrgSettings = defineEndpoint<OrgSettings, Partial<OrgSettings>>({
  id: "settings.updateOrgSettings",
  method: "PATCH",
  path: "/admin/v1/settings/org",
  layer: "converse-admin",
  kind: "update",
  summary: "Change one or more organisation settings.",
  response: "OrgSettings",
  request: "Partial<OrgSettings>",
  usedBy: ["/settings/org"],
});

export const getEditionSummary = defineEndpoint<EditionSummary>({
  id: "settings.getEditionSummary",
  method: "GET",
  path: "/admin/v1/settings/edition",
  layer: "converse-admin",
  kind: "get",
  summary: "The three editions, which one you have, the subscription and open support cases.",
  response: "EditionSummary",
  usedBy: ["/settings/edition"],
});

export const contactSupport = defineEndpoint<ActionResult, SupportCase>({
  id: "settings.contactSupport",
  method: "POST",
  path: "/admin/v1/settings/edition/cases",
  layer: "converse-admin",
  kind: "action",
  summary: "Open a support case with your named support engineer.",
  response: "ActionResult",
  request: "SupportCase",
  usedBy: ["/settings/edition"],
});

export const askAboutSovereign = defineEndpoint<ActionResult, ActionRequest>({
  id: "settings.askAboutSovereign",
  method: "POST",
  path: "/admin/v1/settings/edition/actions/ask-about-sovereign",
  layer: "converse-admin",
  kind: "action",
  summary: "Ask for the Sovereign edition comparison.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/settings/edition"],
});

export const getBranding = defineEndpoint<BrandingView>({
  id: "settings.getBranding",
  method: "GET",
  path: "/admin/v1/settings/branding",
  layer: "converse-admin",
  kind: "get",
  summary: "Workspace name, sign-in message, disclaimer, accent colour, and banners to users.",
  response: "BrandingView",
  usedBy: ["/settings/branding"],
});

export const updateBranding = defineEndpoint<BrandingSettings, Partial<BrandingSettings>>({
  id: "settings.updateBranding",
  method: "PATCH",
  path: "/admin/v1/settings/branding",
  layer: "converse-admin",
  kind: "update",
  summary: "Change the branding.",
  response: "BrandingSettings",
  request: "Partial<BrandingSettings>",
  usedBy: ["/settings/branding"],
});

export const createBanner = defineEndpoint<ActionResult, BannerCreate>({
  id: "settings.createBanner",
  method: "POST",
  path: "/admin/v1/settings/branding/banners",
  layer: "converse-admin",
  kind: "action",
  summary: "Publish a banner to everyone or one group.",
  response: "ActionResult",
  request: "BannerCreate",
  usedBy: ["/settings/branding"],
});

export const getDataPrivacy = defineEndpoint<DataView>({
  id: "settings.getDataPrivacy",
  method: "GET",
  path: "/admin/v1/settings/data",
  layer: "converse-admin",
  kind: "get",
  summary: "Retention, legal holds, eDiscovery requests and DPDP personal data requests.",
  response: "DataView",
  usedBy: ["/settings/data"],
});

export const updateRetention = defineEndpoint<RetentionRow, RetentionUpdate, { retentionId: string }>({
  id: "settings.updateRetention",
  method: "PATCH",
  path: "/admin/v1/settings/data/retention/{retentionId}",
  layer: "converse-admin",
  kind: "update",
  summary: "Change how long one kind of data is kept. Legal minimums cannot be shortened.",
  response: "RetentionRow",
  request: "RetentionUpdate",
  pathParams: ["retentionId"],
  usedBy: ["/settings/data"],
});

export const createHold = defineEndpoint<ActionResult, HoldCreate>({
  id: "settings.createHold",
  method: "POST",
  path: "/admin/v1/settings/data/holds",
  layer: "converse-admin",
  kind: "action",
  summary: "Put a legal hold on people or a group; held items are not deleted.",
  response: "ActionResult",
  request: "HoldCreate",
  usedBy: ["/settings/data"],
});

export const requestSearch = defineEndpoint<ActionResult, SearchRequest>({
  id: "settings.requestSearch",
  method: "POST",
  path: "/admin/v1/settings/data/searches",
  layer: "converse-admin",
  kind: "action",
  summary: "Request an eDiscovery search. It runs only after a second approver agrees.",
  response: "ActionResult",
  request: "SearchRequest",
  usedBy: ["/settings/data"],
});

export const erasePersonData = defineEndpoint<ActionResult, EraseRequest>({
  id: "settings.erasePersonData",
  method: "POST",
  path: "/admin/v1/settings/data/actions/erase",
  layer: "converse-admin",
  kind: "action",
  summary: "Schedule erasure of one person's data. Needs a second approver.",
  response: "ActionResult",
  request: "EraseRequest",
  usedBy: ["/settings/data"],
});

export const listNotifications = defineEndpoint<ListResponse<NotificationRow>>({
  id: "settings.listNotifications",
  method: "GET",
  path: "/admin/v1/settings/notifications",
  layer: "converse-admin",
  kind: "list",
  summary: "Where each kind of admin alert goes: email, Teams, SMS.",
  response: "ListResponse<NotificationRow>",
  usedBy: ["/settings/notifications"],
});

export const updateNotification = defineEndpoint<NotificationRow, NotificationUpdate, { notificationId: string }>({
  id: "settings.updateNotification",
  method: "PATCH",
  path: "/admin/v1/settings/notifications/{notificationId}",
  layer: "converse-admin",
  kind: "update",
  summary: "Turn a channel on or off for one kind of alert.",
  response: "NotificationRow",
  request: "NotificationUpdate",
  pathParams: ["notificationId"],
  usedBy: ["/settings/notifications"],
});

export const getApi = defineEndpoint<ApiView>({
  id: "settings.getApi",
  method: "GET",
  path: "/admin/v1/settings/api",
  layer: "converse-admin",
  kind: "get",
  summary: "Admin API examples, base URL, authentication, and webhooks.",
  response: "ApiView",
  usedBy: ["/settings/api"],
});

export const addWebhook = defineEndpoint<ActionResult, WebhookCreate>({
  id: "settings.addWebhook",
  method: "POST",
  path: "/admin/v1/settings/api/webhooks",
  layer: "converse-admin",
  kind: "action",
  summary: "Send chosen events to one of your own HTTPS endpoints.",
  response: "ActionResult",
  request: "WebhookCreate",
  usedBy: ["/settings/api"],
});

