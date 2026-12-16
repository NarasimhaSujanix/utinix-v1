// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Users & access endpoints. Layer: keystone (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AttributeMappingRow,
  ConditionsRow,
  ConsumersSettings,
  ConsumersSummary,
  CreateSettings,
  CreateSummary,
  DelegationsRow,
  DirectorySettings,
  DirectorySummary,
  DocumentsRow,
  DocumentsSummary,
  ExternalSummary,
  FeaturesRow,
  FlaggedRow,
  GroupsRow,
  LifecycleRow,
  LifecycleSummary,
  ModelAccessRow,
  RequestsSummary,
  ReviewsRow,
  RolesRow,
  ServiceRow,
  SessionsRow,
  SessionsSummary,
  SigninSettings,
  SigninSummary,
  TemplatesSummary,
  TesterSettings,
  TesterSummary,
  UserAccessRow,
  UserAccessView,
  UserActivityRow,
  UserActivityView,
  UserHistoryRow,
  UserHistoryView,
  UserOverviewSettings,
  UserOverviewView,
  UserSigninView,
  UsersRow,
  UsersSettings,
  UsersSummary,
  VendorAccessSettings,
  VendorAccessView,
  VendorActivityRow,
  VendorActivityRow2,
  VendorActivityView,
  VendorOverviewRow,
  VendorOverviewView,
  VendorPeopleRow,
  VendorPeopleView,
  VendorSettingsSettings,
  VendorSettingsView,
  VendorsRow,
  VendorsSummary,
} from "../types/access";

export const getUsersSummary = defineEndpoint<UsersSummary>({
  id: "access.getUsersSummary",
  method: "GET",
  path: "/admin/v1/access/users/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Users.",
  response: "UsersSummary",
  mock: "access/users.summary.json",
  usedBy: ["/access/users"],
});

export const updateUsersSettings = defineEndpoint<UsersSettings, Partial<UsersSettings>>({
  id: "access.updateUsersSettings",
  method: "PATCH",
  path: "/admin/v1/access/users/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Users & access › Users. Send only the fields that changed.",
  response: "UsersSettings",
  request: "Partial<UsersSettings>",
  mock: "access/users.summary.json",
  usedBy: ["/access/users"],
});

export const listUsers = defineEndpoint<ListResponse<UsersRow>>({
  id: "access.listUsers",
  method: "GET",
  path: "/admin/v1/access/users",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Users" table on Users & access › Users.',
  response: "ListResponse<UsersRow>",
  mock: "access/users.list.json",
  usedBy: ["/access/users"],
});

export const importCsv = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.importCsv",
  method: "POST",
  path: "/admin/v1/access/users/actions/import-csv",
  layer: "keystone",
  kind: "action",
  summary: '"Import CSV" on Users & access › Users.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/users"],
});

export const inviteDirectory = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.inviteDirectory",
  method: "POST",
  path: "/admin/v1/access/users/actions/invite-directory",
  layer: "keystone",
  kind: "action",
  summary: '"Invite from directory" on Users & access › Users.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/users"],
});

export const createUser = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.createUser",
  method: "POST",
  path: "/admin/v1/access/users/actions/create-user",
  layer: "keystone",
  kind: "action",
  summary: '"Create user" on Users & access › Users.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/users"],
});

export const getCreateSummary = defineEndpoint<CreateSummary>({
  id: "access.getCreateSummary",
  method: "GET",
  path: "/admin/v1/access/create/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Create & onboard.",
  response: "CreateSummary",
  mock: "access/create.summary.json",
  usedBy: ["/access/create"],
});

export const updateCreateSettings = defineEndpoint<CreateSettings, Partial<CreateSettings>>({
  id: "access.updateCreateSettings",
  method: "PATCH",
  path: "/admin/v1/access/create/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Users & access › Create & onboard. Send only the fields that changed.",
  response: "CreateSettings",
  request: "Partial<CreateSettings>",
  mock: "access/create.summary.json",
  usedBy: ["/access/create"],
});

export const importManyCsv = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.importManyCsv",
  method: "POST",
  path: "/admin/v1/access/create/actions/import-many-csv",
  layer: "keystone",
  kind: "action",
  summary: '"Import many from CSV" on Users & access › Create & onboard.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/create"],
});

export const n1 = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.n1",
  method: "POST",
  path: "/admin/v1/access/create/actions/1",
  layer: "keystone",
  kind: "action",
  summary: '"1 Who" on Users & access › Create & onboard.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/create"],
});

export const n2Details = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.n2Details",
  method: "POST",
  path: "/admin/v1/access/create/actions/2-details",
  layer: "keystone",
  kind: "action",
  summary: '"2 Details" on Users & access › Create & onboard.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/create"],
});

export const n3Access = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.n3Access",
  method: "POST",
  path: "/admin/v1/access/create/actions/3-access",
  layer: "keystone",
  kind: "action",
  summary: '"3 Access" on Users & access › Create & onboard.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/create"],
});

export const n4Sign = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.n4Sign",
  method: "POST",
  path: "/admin/v1/access/create/actions/4-sign",
  layer: "keystone",
  kind: "action",
  summary: '"4 Sign-in" on Users & access › Create & onboard.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/create"],
});

export const n5Review = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.n5Review",
  method: "POST",
  path: "/admin/v1/access/create/actions/5-review",
  layer: "keystone",
  kind: "action",
  summary: '"5 Review" on Users & access › Create & onboard.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/create"],
});

export const nextDetails = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.nextDetails",
  method: "POST",
  path: "/admin/v1/access/create/actions/next-details",
  layer: "keystone",
  kind: "action",
  summary: '"Next: Details" on Users & access › Create & onboard.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/create"],
});

export const getLifecycleSummary = defineEndpoint<LifecycleSummary>({
  id: "access.getLifecycleSummary",
  method: "GET",
  path: "/admin/v1/access/lifecycle/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Joiners, movers, leavers.",
  response: "LifecycleSummary",
  mock: "access/lifecycle.summary.json",
  usedBy: ["/access/lifecycle"],
});

export const listLifecycle = defineEndpoint<ListResponse<LifecycleRow>>({
  id: "access.listLifecycle",
  method: "GET",
  path: "/admin/v1/access/lifecycle",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Joiners, movers, leavers" table on Users & access › Joiners, movers, leavers.',
  response: "ListResponse<LifecycleRow>",
  mock: "access/lifecycle.list.json",
  usedBy: ["/access/lifecycle"],
});

export const rules = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.rules",
  method: "POST",
  path: "/admin/v1/access/lifecycle/actions/rules",
  layer: "keystone",
  kind: "action",
  summary: '"Rules" on Users & access › Joiners, movers, leavers.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/lifecycle"],
});

export const handOverLifecycle = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "access.handOverLifecycle",
  method: "POST",
  path: "/admin/v1/access/lifecycle/{id}/actions/hand-over",
  layer: "keystone",
  kind: "action",
  summary: '"Hand over" on Users & access › Joiners, movers, leavers (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/access/lifecycle"],
});

export const listDelegations = defineEndpoint<ListResponse<DelegationsRow>>({
  id: "access.listDelegations",
  method: "GET",
  path: "/admin/v1/access/delegations",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Delegations" table on Users & access › Delegations.',
  response: "ListResponse<DelegationsRow>",
  mock: "access/delegations.list.json",
  usedBy: ["/access/delegations"],
});

export const createDelegation = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.createDelegation",
  method: "POST",
  path: "/admin/v1/access/delegations/actions/new-delegation",
  layer: "keystone",
  kind: "action",
  summary: '"New delegation" on Users & access › Delegations.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/delegations"],
});

export const listGroups = defineEndpoint<ListResponse<GroupsRow>>({
  id: "access.listGroups",
  method: "GET",
  path: "/admin/v1/access/groups",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Groups" table on Users & access › Groups.',
  response: "ListResponse<GroupsRow>",
  mock: "access/groups.list.json",
  usedBy: ["/access/groups"],
});

export const syncNow = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.syncNow",
  method: "POST",
  path: "/admin/v1/access/groups/actions/sync-now",
  layer: "keystone",
  kind: "action",
  summary: '"Sync now" on Users & access › Groups.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/groups"],
});

export const listRoles = defineEndpoint<ListResponse<RolesRow>>({
  id: "access.listRoles",
  method: "GET",
  path: "/admin/v1/access/roles",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Admin roles" table on Users & access › Admin roles.',
  response: "ListResponse<RolesRow>",
  mock: "access/roles.list.json",
  usedBy: ["/access/roles"],
});

export const assignRole = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.assignRole",
  method: "POST",
  path: "/admin/v1/access/roles/actions/assign-role",
  layer: "keystone",
  kind: "action",
  summary: '"Assign a role" on Users & access › Admin roles.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/roles"],
});

export const listFeatures = defineEndpoint<ListResponse<FeaturesRow>>({
  id: "access.listFeatures",
  method: "GET",
  path: "/admin/v1/access/features",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Feature permissions" table on Users & access › Feature permissions.',
  response: "ListResponse<FeaturesRow>",
  mock: "access/features.list.json",
  usedBy: ["/access/features"],
});

export const updateFeature = defineEndpoint<FeaturesRow, Partial<FeaturesRow>, { id: string }>({
  id: "access.updateFeature",
  method: "PATCH",
  path: "/admin/v1/access/features/{id}",
  layer: "keystone",
  kind: "update",
  summary: 'Change a row of the "Feature permissions" table (the toggles and choices in its cells).',
  response: "FeaturesRow",
  request: "Partial<FeaturesRow>",
  pathParams: ["id"],
  mock: "access/features.list.json",
  usedBy: ["/access/features"],
});

export const listModelAccess = defineEndpoint<ListResponse<ModelAccessRow>>({
  id: "access.listModelAccess",
  method: "GET",
  path: "/admin/v1/access/features/model-access",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Model access" table on Users & access › Feature permissions.',
  response: "ListResponse<ModelAccessRow>",
  mock: "access/features.model-access.json",
  usedBy: ["/access/features"],
});

export const updateModelAcces = defineEndpoint<ModelAccessRow, Partial<ModelAccessRow>, { id: string }>({
  id: "access.updateModelAcces",
  method: "PATCH",
  path: "/admin/v1/access/features/model-access/{id}",
  layer: "keystone",
  kind: "update",
  summary: 'Change a row of the "Model access" table (the toggles and choices in its cells).',
  response: "ModelAccessRow",
  request: "Partial<ModelAccessRow>",
  pathParams: ["id"],
  mock: "access/features.model-access.json",
  usedBy: ["/access/features"],
});

export const previewPersonAccess = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.previewPersonAccess",
  method: "POST",
  path: "/admin/v1/access/features/actions/preview-person-access",
  layer: "keystone",
  kind: "action",
  summary: '"Preview a person’s access" on Users & access › Feature permissions.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/features"],
});

export const save = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.save",
  method: "POST",
  path: "/admin/v1/access/features/actions/save",
  layer: "keystone",
  kind: "action",
  summary: '"Save" on Users & access › Feature permissions.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/features"],
});

export const getTemplatesSummary = defineEndpoint<TemplatesSummary>({
  id: "access.getTemplatesSummary",
  method: "GET",
  path: "/admin/v1/access/templates/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Access templates.",
  response: "TemplatesSummary",
  mock: "access/templates.summary.json",
  usedBy: ["/access/templates"],
});

export const createTemplate = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.createTemplate",
  method: "POST",
  path: "/admin/v1/access/templates/actions/new-template",
  layer: "keystone",
  kind: "action",
  summary: '"New template" on Users & access › Access templates.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/templates"],
});

export const getDocumentsSummary = defineEndpoint<DocumentsSummary>({
  id: "access.getDocumentsSummary",
  method: "GET",
  path: "/admin/v1/access/documents/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Document permissions.",
  response: "DocumentsSummary",
  mock: "access/documents.summary.json",
  usedBy: ["/access/documents"],
});

export const listDocuments = defineEndpoint<ListResponse<DocumentsRow>>({
  id: "access.listDocuments",
  method: "GET",
  path: "/admin/v1/access/documents",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Document permissions" table on Users & access › Document permissions.',
  response: "ListResponse<DocumentsRow>",
  mock: "access/documents.list.json",
  usedBy: ["/access/documents"],
});

export const syncPermissions = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.syncPermissions",
  method: "POST",
  path: "/admin/v1/access/documents/actions/sync-permissions",
  layer: "keystone",
  kind: "action",
  summary: '"Sync permissions" on Users & access › Document permissions.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/documents"],
});

export const getTesterSummary = defineEndpoint<TesterSummary>({
  id: "access.getTesterSummary",
  method: "GET",
  path: "/admin/v1/access/tester/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Permission tester.",
  response: "TesterSummary",
  mock: "access/tester.summary.json",
  usedBy: ["/access/tester"],
});

export const updateTesterSettings = defineEndpoint<TesterSettings, Partial<TesterSettings>>({
  id: "access.updateTesterSettings",
  method: "PATCH",
  path: "/admin/v1/access/tester/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Users & access › Permission tester. Send only the fields that changed.",
  response: "TesterSettings",
  request: "Partial<TesterSettings>",
  mock: "access/tester.summary.json",
  usedBy: ["/access/tester"],
});

export const runTest = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.runTest",
  method: "POST",
  path: "/admin/v1/access/tester/actions/run-test",
  layer: "keystone",
  kind: "action",
  summary: '"Run test" on Users & access › Permission tester.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/tester"],
});

export const getVendorsSummary = defineEndpoint<VendorsSummary>({
  id: "access.getVendorsSummary",
  method: "GET",
  path: "/admin/v1/access/vendors/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Vendors & partners.",
  response: "VendorsSummary",
  mock: "access/vendors.summary.json",
  usedBy: ["/access/vendors"],
});

export const listVendors = defineEndpoint<ListResponse<VendorsRow>>({
  id: "access.listVendors",
  method: "GET",
  path: "/admin/v1/access/vendors",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Vendors & partners" table on Users & access › Vendors & partners.',
  response: "ListResponse<VendorsRow>",
  mock: "access/vendors.list.json",
  usedBy: ["/access/vendors"],
});

export const activity = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.activity",
  method: "POST",
  path: "/admin/v1/access/vendors/actions/activity",
  layer: "keystone",
  kind: "action",
  summary: '"Activity" on Users & access › Vendors & partners.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/vendors"],
});

export const addOrganisation = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.addOrganisation",
  method: "POST",
  path: "/admin/v1/access/vendors/actions/add-organisation",
  layer: "keystone",
  kind: "action",
  summary: '"Add organisation" on Users & access › Vendors & partners.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/vendors"],
});

export const getConsumersSummary = defineEndpoint<ConsumersSummary>({
  id: "access.getConsumersSummary",
  method: "GET",
  path: "/admin/v1/access/consumers/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Consumer channels.",
  response: "ConsumersSummary",
  mock: "access/consumers.summary.json",
  usedBy: ["/access/consumers"],
});

export const updateConsumersSettings = defineEndpoint<ConsumersSettings, Partial<ConsumersSettings>>({
  id: "access.updateConsumersSettings",
  method: "PATCH",
  path: "/admin/v1/access/consumers/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Users & access › Consumer channels. Send only the fields that changed.",
  response: "ConsumersSettings",
  request: "Partial<ConsumersSettings>",
  mock: "access/consumers.summary.json",
  usedBy: ["/access/consumers"],
});

export const activity2 = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.activity2",
  method: "POST",
  path: "/admin/v1/access/consumers/actions/activity",
  layer: "keystone",
  kind: "action",
  summary: '"Activity" on Users & access › Consumer channels.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/consumers"],
});

export const settings = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.settings",
  method: "POST",
  path: "/admin/v1/access/consumers/actions/settings",
  layer: "keystone",
  kind: "action",
  summary: '"Settings" on Users & access › Consumer channels.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/consumers"],
});

export const getExternalSummary = defineEndpoint<ExternalSummary>({
  id: "access.getExternalSummary",
  method: "GET",
  path: "/admin/v1/access/external/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › External activity.",
  response: "ExternalSummary",
  mock: "access/external.summary.json",
  usedBy: ["/access/external"],
});

export const listFlagged = defineEndpoint<ListResponse<FlaggedRow>>({
  id: "access.listFlagged",
  method: "GET",
  path: "/admin/v1/access/external/flagged",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Flagged" table on Users & access › External activity.',
  response: "ListResponse<FlaggedRow>",
  mock: "access/external.flagged.json",
  usedBy: ["/access/external"],
});

export const listVendorActivity = defineEndpoint<ListResponse<VendorActivityRow>>({
  id: "access.listVendorActivity",
  method: "GET",
  path: "/admin/v1/access/external/vendor-activity",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Vendor activity" table on Users & access › External activity.',
  response: "ListResponse<VendorActivityRow>",
  mock: "access/external.vendor-activity.json",
  usedBy: ["/access/external"],
});

export const exportAction = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.exportAction",
  method: "POST",
  path: "/admin/v1/access/external/actions/export",
  layer: "keystone",
  kind: "action",
  summary: '"Export" on Users & access › External activity.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/external"],
});

export const viewFlagged = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "access.viewFlagged",
  method: "POST",
  path: "/admin/v1/access/external/flagged/{id}/actions/view",
  layer: "keystone",
  kind: "action",
  summary: '"View" on Users & access › External activity (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/access/external"],
});

export const closeFlagged = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "access.closeFlagged",
  method: "POST",
  path: "/admin/v1/access/external/flagged/{id}/actions/close",
  layer: "keystone",
  kind: "action",
  summary: '"Close" on Users & access › External activity (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/access/external"],
});

export const listReviews = defineEndpoint<ListResponse<ReviewsRow>>({
  id: "access.listReviews",
  method: "GET",
  path: "/admin/v1/access/reviews",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Access reviews" table on Users & access › Access reviews.',
  response: "ListResponse<ReviewsRow>",
  mock: "access/reviews.list.json",
  usedBy: ["/access/reviews"],
});

export const scheduleReview = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.scheduleReview",
  method: "POST",
  path: "/admin/v1/access/reviews/actions/schedule-review",
  layer: "keystone",
  kind: "action",
  summary: '"Schedule review" on Users & access › Access reviews.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/reviews"],
});

export const remind = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.remind",
  method: "POST",
  path: "/admin/v1/access/reviews/actions/remind",
  layer: "keystone",
  kind: "action",
  summary: '"Remind" on Users & access › Access reviews.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/reviews"],
});

export const getRequestsSummary = defineEndpoint<RequestsSummary>({
  id: "access.getRequestsSummary",
  method: "GET",
  path: "/admin/v1/access/requests/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Requests.",
  response: "RequestsSummary",
  mock: "access/requests.summary.json",
  usedBy: ["/access/requests"],
});

export const decline = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.decline",
  method: "POST",
  path: "/admin/v1/access/requests/actions/decline",
  layer: "keystone",
  kind: "action",
  summary: '"Decline" on Users & access › Requests.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/requests"],
});

export const approve = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.approve",
  method: "POST",
  path: "/admin/v1/access/requests/actions/approve",
  layer: "keystone",
  kind: "action",
  summary: '"Approve" on Users & access › Requests.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/requests"],
});

export const getSessionsSummary = defineEndpoint<SessionsSummary>({
  id: "access.getSessionsSummary",
  method: "GET",
  path: "/admin/v1/access/sessions/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Sessions & devices.",
  response: "SessionsSummary",
  mock: "access/sessions.summary.json",
  usedBy: ["/access/sessions"],
});

export const listSessions = defineEndpoint<ListResponse<SessionsRow>>({
  id: "access.listSessions",
  method: "GET",
  path: "/admin/v1/access/sessions",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Sessions & devices" table on Users & access › Sessions & devices.',
  response: "ListResponse<SessionsRow>",
  mock: "access/sessions.list.json",
  usedBy: ["/access/sessions"],
});

export const endHighRiskSessions = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.endHighRiskSessions",
  method: "POST",
  path: "/admin/v1/access/sessions/actions/end-high-risk-sessions",
  layer: "keystone",
  kind: "action",
  summary: '"End high-risk sessions" on Users & access › Sessions & devices.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/sessions"],
});

export const endSession = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "access.endSession",
  method: "POST",
  path: "/admin/v1/access/sessions/{id}/actions/end",
  layer: "keystone",
  kind: "action",
  summary: '"End" on Users & access › Sessions & devices (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/access/sessions"],
});

export const listService = defineEndpoint<ListResponse<ServiceRow>>({
  id: "access.listService",
  method: "GET",
  path: "/admin/v1/access/service",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Service accounts" table on Users & access › Service accounts.',
  response: "ListResponse<ServiceRow>",
  mock: "access/service.list.json",
  usedBy: ["/access/service"],
});

export const getDirectorySummary = defineEndpoint<DirectorySummary>({
  id: "access.getDirectorySummary",
  method: "GET",
  path: "/admin/v1/access/directory/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Directory & SSO.",
  response: "DirectorySummary",
  mock: "access/directory.summary.json",
  usedBy: ["/access/directory"],
});

export const updateDirectorySettings = defineEndpoint<DirectorySettings, Partial<DirectorySettings>>({
  id: "access.updateDirectorySettings",
  method: "PATCH",
  path: "/admin/v1/access/directory/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Users & access › Directory & SSO. Send only the fields that changed.",
  response: "DirectorySettings",
  request: "Partial<DirectorySettings>",
  mock: "access/directory.summary.json",
  usedBy: ["/access/directory"],
});

export const listAttributeMapping = defineEndpoint<ListResponse<AttributeMappingRow>>({
  id: "access.listAttributeMapping",
  method: "GET",
  path: "/admin/v1/access/directory/attribute-mapping",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Attribute mapping" table on Users & access › Directory & SSO.',
  response: "ListResponse<AttributeMappingRow>",
  mock: "access/directory.attribute-mapping.json",
  usedBy: ["/access/directory"],
});

export const testSign = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.testSign",
  method: "POST",
  path: "/admin/v1/access/directory/actions/test-sign",
  layer: "keystone",
  kind: "action",
  summary: '"Test sign-in" on Users & access › Directory & SSO.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/directory"],
});

export const getSigninSummary = defineEndpoint<SigninSummary>({
  id: "access.getSigninSummary",
  method: "GET",
  path: "/admin/v1/access/signin/summary",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Users & access › Sign-in policies.",
  response: "SigninSummary",
  mock: "access/signin.summary.json",
  usedBy: ["/access/signin"],
});

export const updateSigninSettings = defineEndpoint<SigninSettings, Partial<SigninSettings>>({
  id: "access.updateSigninSettings",
  method: "PATCH",
  path: "/admin/v1/access/signin/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Users & access › Sign-in policies. Send only the fields that changed.",
  response: "SigninSettings",
  request: "Partial<SigninSettings>",
  mock: "access/signin.summary.json",
  usedBy: ["/access/signin"],
});

export const listConditions = defineEndpoint<ListResponse<ConditionsRow>>({
  id: "access.listConditions",
  method: "GET",
  path: "/admin/v1/access/signin/conditions",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "Conditions" table on Users & access › Sign-in policies.',
  response: "ListResponse<ConditionsRow>",
  mock: "access/signin.conditions.json",
  usedBy: ["/access/signin"],
});

export const updateCondition = defineEndpoint<ConditionsRow, Partial<ConditionsRow>, { id: string }>({
  id: "access.updateCondition",
  method: "PATCH",
  path: "/admin/v1/access/signin/conditions/{id}",
  layer: "keystone",
  kind: "update",
  summary: 'Change a row of the "Conditions" table (the toggles and choices in its cells).',
  response: "ConditionsRow",
  request: "Partial<ConditionsRow>",
  pathParams: ["id"],
  mock: "access/signin.conditions.json",
  usedBy: ["/access/signin"],
});

export const save2 = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.save2",
  method: "POST",
  path: "/admin/v1/access/signin/actions/save",
  layer: "keystone",
  kind: "action",
  summary: '"Save" on Users & access › Sign-in policies.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/signin"],
});

export const getUserOverview = defineEndpoint<UserOverviewView, undefined, { userId: string }>({
  id: "access.getUserOverview",
  method: "GET",
  path: "/admin/v1/users/{userId}",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on User › overview.",
  response: "UserOverviewView",
  pathParams: ["userId"],
  mock: "access/user-overview.summary.json",
  usedBy: ["/user/:id"],
});

export const updateUserSettings = defineEndpoint<
  UserOverviewSettings,
  Partial<UserOverviewSettings>,
  { userId: string }
>({
  id: "access.updateUserSettings",
  method: "PATCH",
  path: "/admin/v1/users/{userId}/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on User › overview. Send only the fields that changed.",
  response: "UserOverviewSettings",
  request: "Partial<UserOverviewSettings>",
  pathParams: ["userId"],
  mock: "access/user-overview.summary.json",
  usedBy: ["/user/:id"],
});

export const signOutEverywhere = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.signOutEverywhere",
  method: "POST",
  path: "/admin/v1/users/{userId}/actions/sign-out-everywhere",
  layer: "keystone",
  kind: "action",
  summary: '"Sign out everywhere" on User › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id"],
});

export const suspend = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.suspend",
  method: "POST",
  path: "/admin/v1/users/{userId}/actions/suspend",
  layer: "keystone",
  kind: "action",
  summary: '"Suspend" on User › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id"],
});

export const getVendorOverview = defineEndpoint<VendorOverviewView, undefined, { vendorId: string }>({
  id: "access.getVendorOverview",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Vendor › overview.",
  response: "VendorOverviewView",
  pathParams: ["vendorId"],
  mock: "access/vendor-overview.summary.json",
  usedBy: ["/vendor/:id"],
});

export const listVendorOverview = defineEndpoint<ListResponse<VendorOverviewRow>, undefined, { vendorId: string }>({
  id: "access.listVendorOverview",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}/overview",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "vendor-overview" table on Vendor › overview.',
  response: "ListResponse<VendorOverviewRow>",
  pathParams: ["vendorId"],
  mock: "access/vendor-overview.overview.json",
  usedBy: ["/vendor/:id"],
});

export const invitePeople = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.invitePeople",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/actions/invite-people",
  layer: "keystone",
  kind: "action",
  summary: '"Invite people" on Vendor › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id"],
});

export const suspendOverview = defineEndpoint<ActionResult, ActionRequest, { vendorId: string; id: string }>({
  id: "access.suspendOverview",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/overview/{id}/actions/suspend",
  layer: "keystone",
  kind: "action",
  summary: '"Suspend" on Vendor › overview (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId", "id"],
  usedBy: ["/vendor/:id"],
});

export const reactivateOverview = defineEndpoint<ActionResult, ActionRequest, { vendorId: string; id: string }>({
  id: "access.reactivateOverview",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/overview/{id}/actions/reactivate",
  layer: "keystone",
  kind: "action",
  summary: '"Reactivate" on Vendor › overview (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId", "id"],
  usedBy: ["/vendor/:id"],
});

export const getUserAccess = defineEndpoint<UserAccessView, undefined, { userId: string }>({
  id: "access.getUserAccess",
  method: "GET",
  path: "/admin/v1/users/{userId}/access",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on User › access.",
  response: "UserAccessView",
  pathParams: ["userId"],
  mock: "access/user-access.summary.json",
  usedBy: ["/user/:id/access"],
});

export const listUserAccess = defineEndpoint<ListResponse<UserAccessRow>, undefined, { userId: string }>({
  id: "access.listUserAccess",
  method: "GET",
  path: "/admin/v1/users/{userId}/access/access",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "user-access" table on User › access.',
  response: "ListResponse<UserAccessRow>",
  pathParams: ["userId"],
  mock: "access/user-access.access.json",
  usedBy: ["/user/:id/access"],
});

export const signOutEverywhere2 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.signOutEverywhere2",
  method: "POST",
  path: "/admin/v1/users/{userId}/access/actions/sign-out-everywhere",
  layer: "keystone",
  kind: "action",
  summary: '"Sign out everywhere" on User › access.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/access"],
});

export const suspend2 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.suspend2",
  method: "POST",
  path: "/admin/v1/users/{userId}/access/actions/suspend",
  layer: "keystone",
  kind: "action",
  summary: '"Suspend" on User › access.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/access"],
});

export const getUserSignin = defineEndpoint<UserSigninView, undefined, { userId: string }>({
  id: "access.getUserSignin",
  method: "GET",
  path: "/admin/v1/users/{userId}/signin",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on User › signin.",
  response: "UserSigninView",
  pathParams: ["userId"],
  mock: "access/user-signin.summary.json",
  usedBy: ["/user/:id/signin"],
});

export const signOutEverywhere3 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.signOutEverywhere3",
  method: "POST",
  path: "/admin/v1/users/{userId}/signin/actions/sign-out-everywhere",
  layer: "keystone",
  kind: "action",
  summary: '"Sign out everywhere" on User › signin.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const suspend3 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.suspend3",
  method: "POST",
  path: "/admin/v1/users/{userId}/signin/actions/suspend",
  layer: "keystone",
  kind: "action",
  summary: '"Suspend" on User › signin.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const extendAccount = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.extendAccount",
  method: "POST",
  path: "/admin/v1/users/{userId}/signin/actions/extend-account",
  layer: "keystone",
  kind: "action",
  summary: '"Extend account" on User › signin.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const sendPasswordReset = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.sendPasswordReset",
  method: "POST",
  path: "/admin/v1/users/{userId}/signin/actions/send-password-reset",
  layer: "keystone",
  kind: "action",
  summary: '"Send password reset" on User › signin.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const resetSecondFactor = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.resetSecondFactor",
  method: "POST",
  path: "/admin/v1/users/{userId}/signin/actions/reset-second-factor",
  layer: "keystone",
  kind: "action",
  summary: '"Reset second factor" on User › signin.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const resendActivation = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.resendActivation",
  method: "POST",
  path: "/admin/v1/users/{userId}/signin/actions/resend-activation",
  layer: "keystone",
  kind: "action",
  summary: '"Resend activation" on User › signin.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const end = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.end",
  method: "POST",
  path: "/admin/v1/users/{userId}/signin/actions/end",
  layer: "keystone",
  kind: "action",
  summary: '"End" on User › signin.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const getUserActivity = defineEndpoint<UserActivityView, undefined, { userId: string }>({
  id: "access.getUserActivity",
  method: "GET",
  path: "/admin/v1/users/{userId}/activity",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on User › activity.",
  response: "UserActivityView",
  pathParams: ["userId"],
  mock: "access/user-activity.summary.json",
  usedBy: ["/user/:id/activity"],
});

export const listUserActivity = defineEndpoint<ListResponse<UserActivityRow>, undefined, { userId: string }>({
  id: "access.listUserActivity",
  method: "GET",
  path: "/admin/v1/users/{userId}/activity/activity",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "user-activity" table on User › activity.',
  response: "ListResponse<UserActivityRow>",
  pathParams: ["userId"],
  mock: "access/user-activity.activity.json",
  usedBy: ["/user/:id/activity"],
});

export const signOutEverywhere4 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.signOutEverywhere4",
  method: "POST",
  path: "/admin/v1/users/{userId}/activity/actions/sign-out-everywhere",
  layer: "keystone",
  kind: "action",
  summary: '"Sign out everywhere" on User › activity.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/activity"],
});

export const suspend4 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.suspend4",
  method: "POST",
  path: "/admin/v1/users/{userId}/activity/actions/suspend",
  layer: "keystone",
  kind: "action",
  summary: '"Suspend" on User › activity.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/activity"],
});

export const extendAccount2 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.extendAccount2",
  method: "POST",
  path: "/admin/v1/users/{userId}/activity/actions/extend-account",
  layer: "keystone",
  kind: "action",
  summary: '"Extend account" on User › activity.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/activity"],
});

export const getUserHistory = defineEndpoint<UserHistoryView, undefined, { userId: string }>({
  id: "access.getUserHistory",
  method: "GET",
  path: "/admin/v1/users/{userId}/history",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on User › history.",
  response: "UserHistoryView",
  pathParams: ["userId"],
  mock: "access/user-history.summary.json",
  usedBy: ["/user/:id/history"],
});

export const listUserHistory = defineEndpoint<ListResponse<UserHistoryRow>, undefined, { userId: string }>({
  id: "access.listUserHistory",
  method: "GET",
  path: "/admin/v1/users/{userId}/history/history",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "user-history" table on User › history.',
  response: "ListResponse<UserHistoryRow>",
  pathParams: ["userId"],
  mock: "access/user-history.history.json",
  usedBy: ["/user/:id/history"],
});

export const signOutEverywhere5 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.signOutEverywhere5",
  method: "POST",
  path: "/admin/v1/users/{userId}/history/actions/sign-out-everywhere",
  layer: "keystone",
  kind: "action",
  summary: '"Sign out everywhere" on User › history.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/history"],
});

export const suspend5 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.suspend5",
  method: "POST",
  path: "/admin/v1/users/{userId}/history/actions/suspend",
  layer: "keystone",
  kind: "action",
  summary: '"Suspend" on User › history.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/history"],
});

export const extendAccount3 = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.extendAccount3",
  method: "POST",
  path: "/admin/v1/users/{userId}/history/actions/extend-account",
  layer: "keystone",
  kind: "action",
  summary: '"Extend account" on User › history.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/history"],
});

export const getVendorPeople = defineEndpoint<VendorPeopleView, undefined, { vendorId: string }>({
  id: "access.getVendorPeople",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}/people",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Vendor › people.",
  response: "VendorPeopleView",
  pathParams: ["vendorId"],
  mock: "access/vendor-people.summary.json",
  usedBy: ["/vendor/:id/people"],
});

export const listVendorPeople = defineEndpoint<ListResponse<VendorPeopleRow>, undefined, { vendorId: string }>({
  id: "access.listVendorPeople",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}/people/people",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "vendor-people" table on Vendor › people.',
  response: "ListResponse<VendorPeopleRow>",
  pathParams: ["vendorId"],
  mock: "access/vendor-people.people.json",
  usedBy: ["/vendor/:id/people"],
});

export const invitePeople2 = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.invitePeople2",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/people/actions/invite-people",
  layer: "keystone",
  kind: "action",
  summary: '"Invite people" on Vendor › people.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/people"],
});

export const suspendPeople = defineEndpoint<ActionResult, ActionRequest, { vendorId: string; id: string }>({
  id: "access.suspendPeople",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/people/people/{id}/actions/suspend",
  layer: "keystone",
  kind: "action",
  summary: '"Suspend" on Vendor › people (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId", "id"],
  usedBy: ["/vendor/:id/people"],
});

export const reactivatePeople = defineEndpoint<ActionResult, ActionRequest, { vendorId: string; id: string }>({
  id: "access.reactivatePeople",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/people/people/{id}/actions/reactivate",
  layer: "keystone",
  kind: "action",
  summary: '"Reactivate" on Vendor › people (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId", "id"],
  usedBy: ["/vendor/:id/people"],
});

export const getVendorAccess = defineEndpoint<VendorAccessView, undefined, { vendorId: string }>({
  id: "access.getVendorAccess",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}/access",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Vendor › access.",
  response: "VendorAccessView",
  pathParams: ["vendorId"],
  mock: "access/vendor-access.summary.json",
  usedBy: ["/vendor/:id/access"],
});

export const updateVendorSettings = defineEndpoint<
  VendorAccessSettings,
  Partial<VendorAccessSettings>,
  { vendorId: string }
>({
  id: "access.updateVendorSettings",
  method: "PATCH",
  path: "/admin/v1/vendors/{vendorId}/access/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Vendor › access. Send only the fields that changed.",
  response: "VendorAccessSettings",
  request: "Partial<VendorAccessSettings>",
  pathParams: ["vendorId"],
  mock: "access/vendor-access.summary.json",
  usedBy: ["/vendor/:id/access"],
});

export const invitePeople3 = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.invitePeople3",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/access/actions/invite-people",
  layer: "keystone",
  kind: "action",
  summary: '"Invite people" on Vendor › access.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/access"],
});

export const shareSomethingElse = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.shareSomethingElse",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/access/actions/share-something-else",
  layer: "keystone",
  kind: "action",
  summary: '"Share something else" on Vendor › access.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/access"],
});

export const getVendorActivity = defineEndpoint<VendorActivityView, undefined, { vendorId: string }>({
  id: "access.getVendorActivity",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}/activity",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Vendor › activity.",
  response: "VendorActivityView",
  pathParams: ["vendorId"],
  mock: "access/vendor-activity.summary.json",
  usedBy: ["/vendor/:id/activity"],
});

export const listVendorActivity2 = defineEndpoint<ListResponse<VendorActivityRow2>, undefined, { vendorId: string }>({
  id: "access.listVendorActivity2",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}/activity/activity",
  layer: "keystone",
  kind: "list",
  summary: 'Rows of the "vendor-activity" table on Vendor › activity.',
  response: "ListResponse<VendorActivityRow2>",
  pathParams: ["vendorId"],
  mock: "access/vendor-activity.activity.json",
  usedBy: ["/vendor/:id/activity"],
});

export const invitePeople4 = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.invitePeople4",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/activity/actions/invite-people",
  layer: "keystone",
  kind: "action",
  summary: '"Invite people" on Vendor › activity.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/activity"],
});

export const getVendorSettings = defineEndpoint<VendorSettingsView, undefined, { vendorId: string }>({
  id: "access.getVendorSettings",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}/settings",
  layer: "keystone",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Vendor › settings.",
  response: "VendorSettingsView",
  pathParams: ["vendorId"],
  mock: "access/vendor-settings.summary.json",
  usedBy: ["/vendor/:id/settings"],
});

export const updateVendorSettings2 = defineEndpoint<
  VendorSettingsSettings,
  Partial<VendorSettingsSettings>,
  { vendorId: string }
>({
  id: "access.updateVendorSettings2",
  method: "PATCH",
  path: "/admin/v1/vendors/{vendorId}/settings/settings",
  layer: "keystone",
  kind: "update",
  summary: "Change one or more settings on Vendor › settings. Send only the fields that changed.",
  response: "VendorSettingsSettings",
  request: "Partial<VendorSettingsSettings>",
  pathParams: ["vendorId"],
  mock: "access/vendor-settings.summary.json",
  usedBy: ["/vendor/:id/settings"],
});

export const invitePeople5 = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.invitePeople5",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/settings/actions/invite-people",
  layer: "keystone",
  kind: "action",
  summary: '"Invite people" on Vendor › settings.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/settings"],
});

export const endAccess = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.endAccess",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/settings/actions/end-access",
  layer: "keystone",
  kind: "action",
  summary: '"End access" on Vendor › settings.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/settings"],
});
