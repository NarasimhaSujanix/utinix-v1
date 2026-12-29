// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Users & access endpoints. Layer: keystone (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AccessRequest,
  AccessReview,
  Activation,
  AttributeMappingRow,
  CollectionAccess,
  CollectionAccessUpdate,
  ConsumersSettings,
  ConsumerChannel,
  ConsumerChannelUpdate,
  ConsumersSummary,
  CreateOptions,
  Delegation,
  DelegationCreate,
  DelegationsView,
  DepartmentCreate,
  DepartmentRow,
  DepartmentsView,
  DepartmentUpdate,
  DirectorySettings,
  DirectorySummary,
  DocumentPermissionsView,
  EffectiveAccess,
  ExtensionRequest,
  ExternalView,
  FeaturePermissionsUpdate,
  FeaturePermissionsView,
  GroupCreate,
  GroupDetail,
  GroupMembers,
  GroupsRow,
  GroupsView,
  GroupUpdate,
  Handover,
  LifecycleEvent,
  LifecycleRules,
  LifecycleView,
  LocalUserCreate,
  PermissionTest,
  PermissionTestResult,
  RequestDecision,
  ReviewCreate,
  ReviewDecision,
  ReviewItem,
  ReviewsView,
  RoleAssignment,
  RoleAssignmentCreate,
  RolesView,
  ServiceAccount,
  ServiceAccountCreate,
  ServiceAccountsView,
  ServiceAccountUpdate,
  SessionsRow,
  SessionsSummary,
  SignInCondition,
  SignInConditionSave,
  SignInConditionsView,
  SigninSettings,
  SigninSummary,
  TemplateDelete,
  TemplateRow,
  TemplateSave,
  TemplatesView,
  TesterOptions,
  UserDetail,
  UserImport,
  UserImportResult,
  UserInvite,
  UsersView,
  UserUpdate,
  VendorCreate,
  VendorDetail,
  VendorInvite,
  VendorPersonUpdate,
  VendorShareCreate,
  VendorsView,
  VendorUpdate,
} from "../types/access";

export const listUsers = defineEndpoint<UsersView>({
  id: "access.listUsers",
  method: "GET",
  path: "/admin/v1/users",
  layer: "keystone",
  kind: "list",
  summary: "People in the console: directory staff and local accounts, with the figures and filters on Users.",
  response: "UsersView",
  usedBy: ["/access/users"],
});

export const inviteUsers = defineEndpoint<ActionResult, UserInvite>({
  id: "access.inviteUsers",
  method: "POST",
  path: "/admin/v1/users/invitations",
  layer: "keystone",
  kind: "action",
  summary: "Invite people from the directory for early access; they appear as Invited until first sign-in.",
  response: "ActionResult",
  request: "UserInvite",
  usedBy: ["/access/users"],
});

export const importUsers = defineEndpoint<UserImportResult, UserImport>({
  id: "access.importUsers",
  method: "POST",
  path: "/admin/v1/users/import",
  layer: "keystone",
  kind: "action",
  summary: "Check a CSV of local accounts row by row, and create the ready ones when create is true.",
  response: "UserImportResult",
  request: "UserImport",
  usedBy: ["/access/users", "/access/create"],
});

export const getCreateOptions = defineEndpoint<CreateOptions>({
  id: "access.getCreateOptions",
  method: "GET",
  path: "/admin/v1/users/local/options",
  layer: "keystone",
  kind: "get",
  summary: "What the create-and-onboard wizard offers: kinds, offices, sponsors, templates, groups, sign-in methods.",
  response: "CreateOptions",
  usedBy: ["/access/create"],
});

export const createLocalUser = defineEndpoint<Activation, LocalUserCreate>({
  id: "access.createLocalUser",
  method: "POST",
  path: "/admin/v1/users/local",
  layer: "keystone",
  kind: "action",
  summary: "Create a local account for someone with no directory account. It starts Invited; an activation link is sent.",
  response: "Activation",
  request: "LocalUserCreate",
  usedBy: ["/access/create"],
});

export const getUser = defineEndpoint<UserDetail, undefined, { userId: string }>({
  id: "access.getUser",
  method: "GET",
  path: "/admin/v1/users/{userId}",
  layer: "keystone",
  kind: "get",
  summary: "One person: profile, role, what they own, sign-in, devices, activity and history.",
  response: "UserDetail",
  pathParams: ["userId"],
  usedBy: ["/user/:id", "/user/:id/signin", "/user/:id/activity", "/user/:id/history"],
});

export const updateUser = defineEndpoint<UserDetail, UserUpdate, { userId: string }>({
  id: "access.updateUser",
  method: "PATCH",
  path: "/admin/v1/users/{userId}",
  layer: "keystone",
  kind: "update",
  summary: "Change a person's admin role, or suspend or reactivate them. Recorded in the audit log.",
  response: "UserDetail",
  request: "UserUpdate",
  pathParams: ["userId"],
  usedBy: ["/user/:id"],
});

export const signOutEverywhere = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.signOutEverywhere",
  method: "POST",
  path: "/admin/v1/users/{userId}/actions/sign-out",
  layer: "keystone",
  kind: "action",
  summary: "End all of a person's sessions now.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id"],
});

export const sendPasswordReset = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.sendPasswordReset",
  method: "POST",
  path: "/admin/v1/users/{userId}/actions/password-reset",
  layer: "keystone",
  kind: "action",
  summary: "Send a local account a password reset link.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const resetSecondFactor = defineEndpoint<ActionResult, ActionRequest, { userId: string }>({
  id: "access.resetSecondFactor",
  method: "POST",
  path: "/admin/v1/users/{userId}/actions/reset-second-factor",
  layer: "keystone",
  kind: "action",
  summary: "Clear a local account's second factor; they set it up again at next sign-in.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const resendActivation = defineEndpoint<Activation, ActionRequest, { userId: string }>({
  id: "access.resendActivation",
  method: "POST",
  path: "/admin/v1/users/{userId}/actions/resend-activation",
  layer: "keystone",
  kind: "action",
  summary: "Send a new activation link to a local account.",
  response: "Activation",
  request: "ActionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id/signin"],
});

export const requestExtension = defineEndpoint<ActionResult, ExtensionRequest, { userId: string }>({
  id: "access.requestExtension",
  method: "POST",
  path: "/admin/v1/users/{userId}/actions/request-extension",
  layer: "keystone",
  kind: "action",
  summary: "Ask the sponsor to confirm a later end date for a local account.",
  response: "ActionResult",
  request: "ExtensionRequest",
  pathParams: ["userId"],
  usedBy: ["/user/:id"],
});

export const endDeviceSession = defineEndpoint<ActionResult, ActionRequest, { userId: string; deviceId: string }>({
  id: "access.endDeviceSession",
  method: "POST",
  path: "/admin/v1/users/{userId}/devices/{deviceId}/actions/end",
  layer: "keystone",
  kind: "action",
  summary: "End a person's session on one device.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["userId", "deviceId"],
  usedBy: ["/user/:id/signin"],
});

export const getLifecycle = defineEndpoint<LifecycleView>({
  id: "access.getLifecycle",
  method: "GET",
  path: "/admin/v1/access/lifecycle",
  layer: "keystone",
  kind: "get",
  summary: "Joiner, mover and leaver events from HR and the directory, and the rules applied to them.",
  response: "LifecycleView",
  usedBy: ["/access/lifecycle"],
});

export const updateLifecycleRules = defineEndpoint<LifecycleRules, LifecycleRules>({
  id: "access.updateLifecycleRules",
  method: "PUT",
  path: "/admin/v1/access/lifecycle/rules",
  layer: "keystone",
  kind: "update",
  summary: "Change when joiners, movers and leavers gain and lose access. Applies from the next HRMS feed.",
  response: "LifecycleRules",
  request: "LifecycleRules",
  usedBy: ["/access/lifecycle"],
});

export const handOver = defineEndpoint<LifecycleEvent, Handover, { eventId: string }>({
  id: "access.handOver",
  method: "POST",
  path: "/admin/v1/access/lifecycle/{eventId}/handover",
  layer: "keystone",
  kind: "action",
  summary: "Give what a leaver or mover owns to new owners, who are told and can pass it on.",
  response: "LifecycleEvent",
  request: "Handover",
  pathParams: ["eventId"],
  usedBy: ["/access/lifecycle"],
});

export const listDelegations = defineEndpoint<DelegationsView>({
  id: "access.listDelegations",
  method: "GET",
  path: "/admin/v1/access/delegations",
  layer: "keystone",
  kind: "list",
  summary: "Leave cover and additional charge, with who and what can be delegated.",
  response: "DelegationsView",
  usedBy: ["/access/delegations"],
});

export const createDelegation = defineEndpoint<Delegation, DelegationCreate>({
  id: "access.createDelegation",
  method: "POST",
  path: "/admin/v1/access/delegations",
  layer: "keystone",
  kind: "action",
  summary: "Let one officer act for another for a set time. Both are told; actions are recorded as on behalf of.",
  response: "Delegation",
  request: "DelegationCreate",
  usedBy: ["/access/delegations"],
});

export const endDelegation = defineEndpoint<Delegation, ActionRequest, { delegationId: string }>({
  id: "access.endDelegation",
  method: "POST",
  path: "/admin/v1/access/delegations/{delegationId}/actions/end",
  layer: "keystone",
  kind: "action",
  summary: "End a delegation now. Actions already taken stay recorded.",
  response: "Delegation",
  request: "ActionRequest",
  pathParams: ["delegationId"],
  usedBy: ["/access/delegations"],
});

export const getReviews = defineEndpoint<ReviewsView>({
  id: "access.getReviews",
  method: "GET",
  path: "/admin/v1/access/reviews",
  layer: "keystone",
  kind: "get",
  summary: "Access reviews, the grants waiting on a decision in the current one, and reviewers who haven’t finished.",
  response: "ReviewsView",
  usedBy: ["/access/reviews"],
});

export const scheduleReview = defineEndpoint<AccessReview, ReviewCreate>({
  id: "access.scheduleReview",
  method: "POST",
  path: "/admin/v1/access/reviews",
  layer: "keystone",
  kind: "action",
  summary: "Schedule an access review. Reviewers are told on the start date.",
  response: "AccessReview",
  request: "ReviewCreate",
  usedBy: ["/access/reviews"],
});

export const cancelReview = defineEndpoint<ActionResult, undefined, { reviewId: string }>({
  id: "access.cancelReview",
  method: "DELETE",
  path: "/admin/v1/access/reviews/{reviewId}",
  layer: "keystone",
  kind: "action",
  summary: "Cancel a review that has not started.",
  response: "ActionResult",
  pathParams: ["reviewId"],
  usedBy: ["/access/reviews"],
});

export const decideReviewItem = defineEndpoint<ReviewItem, ReviewDecision, { itemId: string }>({
  id: "access.decideReviewItem",
  method: "PUT",
  path: "/admin/v1/access/reviews/items/{itemId}/decision",
  layer: "keystone",
  kind: "update",
  summary: "Keep or remove one grant in the current review, or undo the decision.",
  response: "ReviewItem",
  request: "ReviewDecision",
  pathParams: ["itemId"],
  usedBy: ["/access/reviews"],
});

export const remindReviewers = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.remindReviewers",
  method: "POST",
  path: "/admin/v1/access/reviews/actions/remind",
  layer: "keystone",
  kind: "action",
  summary: "Remind reviewers who haven’t finished: body { team } names one reviewer team, or all when left out.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/reviews"],
});

export const listRequests = defineEndpoint<ListResponse<AccessRequest>>({
  id: "access.listRequests",
  method: "GET",
  path: "/admin/v1/access/requests",
  layer: "keystone",
  kind: "list",
  summary: "Open staff requests for access, limits or publishing.",
  response: "ListResponse<AccessRequest>",
  usedBy: ["/access/requests"],
});

export const decideRequest = defineEndpoint<ActionResult, RequestDecision, { requestId: string }>({
  id: "access.decideRequest",
  method: "POST",
  path: "/admin/v1/access/requests/{requestId}/decision",
  layer: "keystone",
  kind: "action",
  summary: "Approve or decline a request; the person is told. Approving assistant access adds their group to its audience.",
  response: "ActionResult",
  request: "RequestDecision",
  pathParams: ["requestId"],
  usedBy: ["/access/requests"],
});

export const listServiceAccounts = defineEndpoint<ServiceAccountsView>({
  id: "access.listServiceAccounts",
  method: "GET",
  path: "/admin/v1/access/service-accounts",
  layer: "keystone",
  kind: "list",
  summary: "Non-human identities with their owner, permissions and credential.",
  response: "ServiceAccountsView",
  usedBy: ["/access/service"],
});

export const createServiceAccount = defineEndpoint<ServiceAccount, ServiceAccountCreate>({
  id: "access.createServiceAccount",
  method: "POST",
  path: "/admin/v1/access/service-accounts",
  layer: "keystone",
  kind: "action",
  summary: "Create a service account; its credential is stored in the vault.",
  response: "ServiceAccount",
  request: "ServiceAccountCreate",
  usedBy: ["/access/service"],
});

export const updateServiceAccount = defineEndpoint<ServiceAccount, ServiceAccountUpdate, { accountId: string }>({
  id: "access.updateServiceAccount",
  method: "PATCH",
  path: "/admin/v1/access/service-accounts/{accountId}",
  layer: "keystone",
  kind: "update",
  summary: "Change a service account’s owner, or disable or enable it.",
  response: "ServiceAccount",
  request: "ServiceAccountUpdate",
  pathParams: ["accountId"],
  usedBy: ["/access/service"],
});

export const rotateServiceAccount = defineEndpoint<ServiceAccount, ActionRequest, { accountId: string }>({
  id: "access.rotateServiceAccount",
  method: "POST",
  path: "/admin/v1/access/service-accounts/{accountId}/actions/rotate",
  layer: "keystone",
  kind: "action",
  summary: "Issue a new credential now; the old one keeps working for 24 hours.",
  response: "ServiceAccount",
  request: "ActionRequest",
  pathParams: ["accountId"],
  usedBy: ["/access/service"],
});

export const listSignInConditions = defineEndpoint<SignInConditionsView>({
  id: "access.listSignInConditions",
  method: "GET",
  path: "/admin/v1/access/sign-in-conditions",
  layer: "keystone",
  kind: "list",
  summary: "Conditions on signing in that apply to everyone.",
  response: "SignInConditionsView",
  usedBy: ["/access/signin"],
});

export const createSignInCondition = defineEndpoint<SignInCondition, SignInConditionSave>({
  id: "access.createSignInCondition",
  method: "POST",
  path: "/admin/v1/access/sign-in-conditions",
  layer: "keystone",
  kind: "action",
  summary: "Add a sign-in condition. Recorded in the audit log.",
  response: "SignInCondition",
  request: "SignInConditionSave",
  usedBy: ["/access/signin"],
});

export const updateSignInCondition = defineEndpoint<SignInCondition, SignInConditionSave, { conditionId: string }>({
  id: "access.updateSignInCondition",
  method: "PUT",
  path: "/admin/v1/access/sign-in-conditions/{conditionId}",
  layer: "keystone",
  kind: "update",
  summary: "Change or turn off a sign-in condition. Recorded in the audit log.",
  response: "SignInCondition",
  request: "SignInConditionSave",
  pathParams: ["conditionId"],
  usedBy: ["/access/signin"],
});

export const deleteSignInCondition = defineEndpoint<ActionResult, undefined, { conditionId: string }>({
  id: "access.deleteSignInCondition",
  method: "DELETE",
  path: "/admin/v1/access/sign-in-conditions/{conditionId}",
  layer: "keystone",
  kind: "action",
  summary: "Delete a sign-in condition. Recorded in the audit log.",
  response: "ActionResult",
  pathParams: ["conditionId"],
  usedBy: ["/access/signin"],
});

export const listGroups = defineEndpoint<GroupsView>({
  id: "access.listGroups",
  method: "GET",
  path: "/admin/v1/access/groups",
  layer: "keystone",
  kind: "list",
  summary: "Directory groups with their department, assistants and access template.",
  response: "GroupsView",
  usedBy: ["/access/groups", "/access/departments"],
});

export const getGroup = defineEndpoint<GroupDetail, undefined, { groupId: string }>({
  id: "access.getGroup",
  method: "GET",
  path: "/admin/v1/access/groups/{groupId}",
  layer: "keystone",
  kind: "get",
  summary: "One group: members, the assistants and collections it can use, its features and template.",
  response: "GroupDetail",
  pathParams: ["groupId"],
  usedBy: ["/access/groups", "/access/features", "/access/documents", "/access/templates"],
});

export const createGroup = defineEndpoint<GroupsRow, GroupCreate>({
  id: "access.createGroup",
  method: "POST",
  path: "/admin/v1/access/groups",
  layer: "keystone",
  kind: "action",
  summary: "Create a local group for a team the directory has no group for. Recorded in the audit log.",
  response: "GroupsRow",
  request: "GroupCreate",
  usedBy: ["/access/groups"],
});

export const setGroupMembers = defineEndpoint<GroupsRow, GroupMembers, { groupId: string }>({
  id: "access.setGroupMembers",
  method: "PUT",
  path: "/admin/v1/access/groups/{groupId}/members",
  layer: "keystone",
  kind: "update",
  summary: "Replace the members of a local group. Directory groups are managed in the directory (409).",
  response: "GroupsRow",
  request: "GroupMembers",
  pathParams: ["groupId"],
  usedBy: ["/access/groups"],
});

export const deleteGroup = defineEndpoint<ActionResult, undefined, { groupId: string }>({
  id: "access.deleteGroup",
  method: "DELETE",
  path: "/admin/v1/access/groups/{groupId}",
  layer: "keystone",
  kind: "action",
  summary: "Delete a local group. Members lose what they had only through it. Directory groups cannot be deleted (409).",
  response: "ActionResult",
  pathParams: ["groupId"],
  usedBy: ["/access/groups"],
});

export const updateGroup = defineEndpoint<GroupsRow, GroupUpdate, { groupId: string }>({
  id: "access.updateGroup",
  method: "PATCH",
  path: "/admin/v1/access/groups/{groupId}",
  layer: "keystone",
  kind: "update",
  summary: "Change which assistants a group can use, or its access template. Recorded in the audit log.",
  response: "GroupsRow",
  request: "GroupUpdate",
  pathParams: ["groupId"],
  usedBy: ["/access/groups", "/access/features", "/access/documents"],
});

export const listDepartments = defineEndpoint<DepartmentsView>({
  id: "access.listDepartments",
  method: "GET",
  path: "/admin/v1/access/departments",
  layer: "keystone",
  kind: "list",
  summary: "Departments, the directory groups they are made of, and what their members see.",
  response: "DepartmentsView",
  usedBy: ["/access/departments"],
});

export const createDepartment = defineEndpoint<DepartmentRow, DepartmentCreate>({
  id: "access.createDepartment",
  method: "POST",
  path: "/admin/v1/access/departments",
  layer: "keystone",
  kind: "action",
  summary: "Create a department from a directory group. Recorded in the audit log.",
  response: "DepartmentRow",
  request: "DepartmentCreate",
  usedBy: ["/access/departments"],
});

export const updateDepartment = defineEndpoint<DepartmentRow, DepartmentUpdate, { departmentId: string }>({
  id: "access.updateDepartment",
  method: "PATCH",
  path: "/admin/v1/access/departments/{departmentId}",
  layer: "keystone",
  kind: "update",
  summary: "Change the directory groups a department is made of. Recorded in the audit log.",
  response: "DepartmentRow",
  request: "DepartmentUpdate",
  pathParams: ["departmentId"],
  usedBy: ["/access/departments"],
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

export const getRoles = defineEndpoint<RolesView>({
  id: "access.getRoles",
  method: "GET",
  path: "/admin/v1/access/roles",
  layer: "keystone",
  kind: "get",
  summary: "Admin roles with their permissions, and who holds which role in which scope.",
  response: "RolesView",
  usedBy: ["/access/roles", "/user/:id"],
});

export const assignRole = defineEndpoint<RoleAssignment, RoleAssignmentCreate>({
  id: "access.assignRole",
  method: "POST",
  path: "/admin/v1/access/role-assignments",
  layer: "keystone",
  kind: "action",
  summary: "Give a person an admin role within a scope. 409 if they already hold it there. Recorded in the audit log.",
  response: "RoleAssignment",
  request: "RoleAssignmentCreate",
  usedBy: ["/access/roles", "/user/:id"],
});

export const removeRole = defineEndpoint<ActionResult, undefined, { assignmentId: string }>({
  id: "access.removeRole",
  method: "DELETE",
  path: "/admin/v1/access/role-assignments/{assignmentId}",
  layer: "keystone",
  kind: "action",
  summary: "Take an admin role away at once. Recorded in the audit log.",
  response: "ActionResult",
  pathParams: ["assignmentId"],
  usedBy: ["/access/roles"],
});

export const listTemplates = defineEndpoint<TemplatesView>({
  id: "access.listTemplates",
  method: "GET",
  path: "/admin/v1/access/templates",
  layer: "keystone",
  kind: "list",
  summary: "Access templates: how far up and across the organisation people see, and the groups using each.",
  response: "TemplatesView",
  usedBy: ["/access/templates"],
});

export const createTemplate = defineEndpoint<TemplateRow, TemplateSave>({
  id: "access.createTemplate",
  method: "POST",
  path: "/admin/v1/access/templates",
  layer: "keystone",
  kind: "action",
  summary: "Create an access template and move the chosen groups to it. Recorded in the audit log.",
  response: "TemplateRow",
  request: "TemplateSave",
  usedBy: ["/access/templates"],
});

export const saveTemplate = defineEndpoint<TemplateRow, TemplateSave, { templateId: string }>({
  id: "access.saveTemplate",
  method: "PUT",
  path: "/admin/v1/access/templates/{templateId}",
  layer: "keystone",
  kind: "update",
  summary: "Change an access template, its name or the groups using it. Recorded in the audit log.",
  response: "TemplateRow",
  request: "TemplateSave",
  pathParams: ["templateId"],
  usedBy: ["/access/templates"],
});

export const deleteTemplate = defineEndpoint<ActionResult, TemplateDelete, { templateId: string }>({
  id: "access.deleteTemplate",
  method: "DELETE",
  path: "/admin/v1/access/templates/{templateId}",
  layer: "keystone",
  kind: "action",
  summary: "Delete an access template; groups and collections using it move to another. The last template cannot go (409).",
  response: "ActionResult",
  request: "TemplateDelete",
  pathParams: ["templateId"],
  usedBy: ["/access/templates"],
});

export const getDocumentPermissions = defineEndpoint<DocumentPermissionsView>({
  id: "access.getDocumentPermissions",
  method: "GET",
  path: "/admin/v1/access/document-permissions",
  layer: "vault",
  kind: "get",
  summary: "Which groups can search each collection, by collection and by group.",
  response: "DocumentPermissionsView",
  usedBy: ["/access/documents"],
});

export const updateCollectionAccess = defineEndpoint<CollectionAccess, CollectionAccessUpdate, { collectionId: string }>({
  id: "access.updateCollectionAccess",
  method: "PATCH",
  path: "/admin/v1/access/collections/{collectionId}/access",
  layer: "vault",
  kind: "update",
  summary: "Set who can search a collection: template, all staff, groups and (confidential only) named people. Recorded in the audit log.",
  response: "CollectionAccess",
  request: "CollectionAccessUpdate",
  pathParams: ["collectionId"],
  usedBy: ["/access/documents"],
});

export const syncPermissions = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.syncPermissions",
  method: "POST",
  path: "/admin/v1/access/document-permissions/actions/sync",
  layer: "vault",
  kind: "action",
  summary: "Read each file's own permissions again from its source (SharePoint, file share, e-Office).",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/documents"],
});

export const getTesterOptions = defineEndpoint<TesterOptions>({
  id: "access.getTesterOptions",
  method: "GET",
  path: "/admin/v1/access/permission-tests/options",
  layer: "keystone",
  kind: "get",
  summary: "People and assistants the permission tester can pick from.",
  response: "TesterOptions",
  usedBy: ["/access/tester"],
});

export const runPermissionTest = defineEndpoint<PermissionTestResult, PermissionTest>({
  id: "access.runPermissionTest",
  method: "POST",
  path: "/admin/v1/access/permission-tests",
  layer: "keystone",
  kind: "action",
  summary: "What a person can search and do with an assistant, and what a test question would get them. Changes nothing.",
  response: "PermissionTestResult",
  request: "PermissionTest",
  usedBy: ["/access/tester"],
});

export const getFeaturePermissions = defineEndpoint<FeaturePermissionsView>({
  id: "access.getFeaturePermissions",
  method: "GET",
  path: "/admin/v1/access/feature-permissions",
  layer: "keystone",
  kind: "get",
  summary: "Which features and models each directory group can use, on top of the all-staff default.",
  response: "FeaturePermissionsView",
  usedBy: ["/access/features"],
});

export const updateFeaturePermissions = defineEndpoint<FeaturePermissionsView, FeaturePermissionsUpdate>({
  id: "access.updateFeaturePermissions",
  method: "PATCH",
  path: "/admin/v1/access/feature-permissions",
  layer: "keystone",
  kind: "update",
  summary: "Save ticks changed in the feature and model matrix. Recorded in the audit log.",
  response: "FeaturePermissionsView",
  request: "FeaturePermissionsUpdate",
  usedBy: ["/access/features"],
});

export const getEffectiveAccess = defineEndpoint<EffectiveAccess, undefined, { userId: string }>({
  id: "access.getEffectiveAccess",
  method: "GET",
  path: "/admin/v1/users/{userId}/effective-access",
  layer: "keystone",
  kind: "get",
  summary: "Everything a person can use right now (assistants, features, models, collections, roles) and why.",
  response: "EffectiveAccess",
  pathParams: ["userId"],
  usedBy: ["/access/features", "/access/tester", "/user/:id/access"],
});

export const listVendors = defineEndpoint<VendorsView>({
  id: "access.listVendors",
  method: "GET",
  path: "/admin/v1/vendors",
  layer: "keystone",
  kind: "list",
  summary: "Vendor and partner organisations, with their sponsors, packages and end dates, and the access packages on offer.",
  response: "VendorsView",
  usedBy: ["/access/vendors"],
});

export const createVendor = defineEndpoint<ActionResult, VendorCreate>({
  id: "access.createVendor",
  method: "POST",
  path: "/admin/v1/vendors",
  layer: "keystone",
  kind: "action",
  summary: "Add a vendor organisation with a sponsor, an access package and an end date. Its people are invited next.",
  response: "ActionResult",
  request: "VendorCreate",
  usedBy: ["/access/vendors"],
});

export const getVendor = defineEndpoint<VendorDetail, undefined, { vendorId: string }>({
  id: "access.getVendor",
  method: "GET",
  path: "/admin/v1/vendors/{vendorId}",
  layer: "keystone",
  kind: "get",
  summary: "One vendor organisation: people, package, what is shared, safeguards, limits and activity.",
  response: "VendorDetail",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id", "/vendor/:id/people", "/vendor/:id/access", "/vendor/:id/activity", "/vendor/:id/settings"],
});

export const updateVendor = defineEndpoint<VendorDetail, VendorUpdate, { vendorId: string }>({
  id: "access.updateVendor",
  method: "PATCH",
  path: "/admin/v1/vendors/{vendorId}",
  layer: "keystone",
  kind: "update",
  summary: "Change a vendor's access package or sponsor. A package change applies at next sign-in.",
  response: "VendorDetail",
  request: "VendorUpdate",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/access", "/vendor/:id/settings"],
});

export const inviteVendorPeople = defineEndpoint<ActionResult, VendorInvite, { vendorId: string }>({
  id: "access.inviteVendorPeople",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/people/invitations",
  layer: "keystone",
  kind: "action",
  summary: "Invite people from a vendor organisation to the vendor portal; they appear as Invited.",
  response: "ActionResult",
  request: "VendorInvite",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id"],
});

export const updateVendorPerson = defineEndpoint<ActionResult, VendorPersonUpdate, { vendorId: string; personId: string }>({
  id: "access.updateVendorPerson",
  method: "PATCH",
  path: "/admin/v1/vendors/{vendorId}/people/{personId}",
  layer: "keystone",
  kind: "update",
  summary: "Suspend (and sign out) or reactivate one vendor person.",
  response: "ActionResult",
  request: "VendorPersonUpdate",
  pathParams: ["vendorId", "personId"],
  usedBy: ["/vendor/:id/people"],
});

export const shareWithVendor = defineEndpoint<ActionResult, VendorShareCreate, { vendorId: string }>({
  id: "access.shareWithVendor",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/shares",
  layer: "keystone",
  kind: "action",
  summary: "Share an assistant, a non-confidential collection or a project with a vendor. The sponsor is told.",
  response: "ActionResult",
  request: "VendorShareCreate",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/access"],
});

export const unshareFromVendor = defineEndpoint<ActionResult, undefined, { vendorId: string; shareId: string }>({
  id: "access.unshareFromVendor",
  method: "DELETE",
  path: "/admin/v1/vendors/{vendorId}/shares/{shareId}",
  layer: "keystone",
  kind: "action",
  summary: "Stop sharing something with a vendor.",
  response: "ActionResult",
  pathParams: ["vendorId", "shareId"],
  usedBy: ["/vendor/:id/access"],
});

export const endVendorAccess = defineEndpoint<ActionResult, ActionRequest, { vendorId: string }>({
  id: "access.endVendorAccess",
  method: "POST",
  path: "/admin/v1/vendors/{vendorId}/actions/end-access",
  layer: "keystone",
  kind: "action",
  summary: "Sign out everyone from a vendor and close their accounts now. Activity is kept for audit.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["vendorId"],
  usedBy: ["/vendor/:id/settings"],
});

export const getExternalActivity = defineEndpoint<ExternalView>({
  id: "access.getExternalActivity",
  method: "GET",
  path: "/admin/v1/external/activity",
  layer: "keystone",
  kind: "get",
  summary: "Today's vendor and consumer activity, flagged events and the rules that raise a flag. Personal data is masked.",
  response: "ExternalView",
  usedBy: ["/access/external"],
});

export const closeExternalFlag = defineEndpoint<ActionResult, ActionRequest, { flagId: string }>({
  id: "access.closeExternalFlag",
  method: "POST",
  path: "/admin/v1/external/flags/{flagId}/actions/close",
  layer: "keystone",
  kind: "action",
  summary: "Close a flagged event; it stays in the audit log.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["flagId"],
  usedBy: ["/access/external"],
});

export const reportExternalFlag = defineEndpoint<ActionResult, ActionRequest, { flagId: string }>({
  id: "access.reportExternalFlag",
  method: "POST",
  path: "/admin/v1/external/flags/{flagId}/actions/report",
  layer: "keystone",
  kind: "action",
  summary: "Send a flagged event to security.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["flagId"],
  usedBy: ["/access/external"],
});

export const exportExternalActivity = defineEndpoint<ActionResult, ActionRequest>({
  id: "access.exportExternalActivity",
  method: "POST",
  path: "/admin/v1/external/activity/export",
  layer: "keystone",
  kind: "action",
  summary: "Export external activity as CSV, masked.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/access/external"],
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

export const updateConsumerChannel = defineEndpoint<ConsumerChannel, ConsumerChannelUpdate, { channelId: string }>({
  id: "access.updateConsumerChannel",
  method: "PATCH",
  path: "/admin/v1/access/consumers/channels/{channelId}",
  layer: "keystone",
  kind: "update",
  summary: "Change a consumer channel's greeting, where it shows, or put it in maintenance (a message and the helpline instead).",
  response: "ConsumerChannel",
  request: "ConsumerChannelUpdate",
  pathParams: ["channelId"],
  usedBy: ["/access/consumers"],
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

