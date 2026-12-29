// Settings (prototype p3 and p4): organisation, edition and support, branding and banners, data
// and privacy, notifications, and the admin API, answered from the shared demo model.
import type { ActionResult, ListResponse } from "../../api/types/common";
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
} from "../../api/types/settings";
import { D, personName } from "../model/db";
import { Problem, bodyOf, type Computed } from "./types";

/** type, message, audience, when, status */
type BannerTuple = [string, string, string, string, string];
type HoldTuple = [string, string, string, string];
type DsrTuple = [string, string, string, string, string, string];

const ok = (message: string): ActionResult => ({ ok: true, message });

const org: OrgSettings = { organisationName: "State power utility (demo)", workspaceAddress: "ai.utility.example", defaultLanguage: "English (India)", timeZone: "India (IST, UTC+05:30)" };

const updateOrg: Computed = (ctx): OrgSettings => {
  const b = bodyOf<Partial<OrgSettings>>(ctx);
  if (b.organisationName !== undefined && !b.organisationName.trim()) throw new Problem(422, "name", "The organisation needs a name.");
  Object.assign(org, b);
  return org;
};

const cases = [{ id: "UTX-3290", severity: "P3", summary: "Question about Hindi voice input on older Android phones", opened: "Dec 4" }];

const getEdition: Computed = (): EditionSummary => ({
  editions: [
    { name: "Launch", forWhom: "For a 90-day pilot", deployment: "One GPU server", support: "Business hours", current: false },
    { name: "Enterprise", forWhom: "Organisation-wide rollout", deployment: "Active and standby GPU servers", support: "Business hours, priority incidents", current: true },
    { name: "Sovereign", forWhom: "Air-gapped and regulated sites", deployment: "On-premises, signed offline updates", support: "24×7, named engineer, on-site option", current: false },
  ],
  details: [
    { label: "Subscription", value: "Annual support and updates · renews Apr 1, 2027" },
    { label: "Support contact", value: "hello@utinixai.com" },
    { label: "Open cases", value: `${String(cases.length)} (${cases.map((c) => c.severity).join(", ")})` },
  ],
  openCases: cases,
});

const contactSupport: Computed = (ctx): ActionResult => {
  const b = bodyOf<SupportCase>(ctx);
  if (!b.description?.trim()) throw new Problem(422, "description", "Say what is happening.");
  const id = `UTX-${String(3318 + cases.length - 1)}`;
  cases.push({ id, severity: (b.severity ?? "P3").slice(0, 2), summary: b.description.trim().slice(0, 80), opened: "Today" });
  return ok(`Support case ${id} opened`);
};

const branding: BrandingSettings = { workspaceName: "Utinix AI", signInMessage: "For official use. Sign in with your office account.", disclaimer: "Responses can be wrong – check important figures.", accent: "#9E3B3B" };
const ACCENTS = ["#9E3B3B", "#9F6F3C", "#2A7069", "#3F3B3B"];
const banners = () => D.banners as BannerTuple[];

const getBranding: Computed = (): BrandingView => ({
  settings: branding,
  accents: ACCENTS,
  banners: banners().map((b, i) => ({ id: `bn${String(i)}`, type: b[0], message: b[1], audience: b[2], when: b[3], status: b[4] })),
  audiences: ["All staff", ...D.groups.slice(0, 6).map((g) => g[0])],
});

const updateBranding: Computed = (ctx): BrandingSettings => {
  const b = bodyOf<Partial<BrandingSettings>>(ctx);
  if (b.accent !== undefined && !ACCENTS.includes(b.accent)) throw new Problem(422, "accent", "Choose one of the accent colours.");
  if (b.workspaceName !== undefined && !b.workspaceName.trim()) throw new Problem(422, "name", "The workspace needs a name.");
  Object.assign(branding, b);
  return branding;
};

const fmtDate = (iso: string | undefined) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { month: "short", day: "numeric" }) : "");

const createBanner: Computed = (ctx): ActionResult => {
  const b = bodyOf<BannerCreate>(ctx);
  if (!b.message?.trim()) throw new Problem(422, "message", "Write the message people will see.");
  if (b.start && b.end && b.end < b.start) throw new Problem(422, "dates", "The end date is before the start date.");
  const when = b.start || b.end ? `${fmtDate(b.start) || "Today"} – ${fmtDate(b.end) || "until removed"}` : "From today";
  banners().unshift([b.type || "Information", b.message.trim(), b.audience || "All staff", when, "Active"]);
  return ok("Banner published to the workspace");
};

const RETENTION: RetentionRow[] = [
  { id: "active", data: "Active chats", keep: "Archive after 90 days", options: ["Archive after 30 days", "Archive after 90 days", "Archive after 1 year"], why: "Chats with no new messages for 90 days move to Archived; people can restore them" },
  { id: "archived", data: "Archived chats", keep: "7 years", options: ["1 year", "3 years", "7 years"], why: "Records policy; legal holds override deletion" },
  { id: "files", data: "Uploaded files in chats", keep: "30 days", options: ["7 days", "30 days", "90 days"], why: "Files are not needed after the chat" },
  { id: "audit", data: "Audit log and guardrail decisions", keep: "180 days (minimum)", options: ["180 days (minimum)", "1 year", "3 years"], why: "CERT-In directions require 180 days", minimum: "180 days (minimum)" },
  { id: "traces", data: "Traces and request log", keep: "90 days", options: ["30 days", "90 days", "1 year"], why: "Debugging and cost reports" },
  { id: "memory", data: "Memory", keep: "Until the person deletes it", options: ["Until the person deletes it", "1 year"], why: "User controls it in Settings" },
  { id: "tasks", data: "Scheduled task results", keep: "90 days", options: ["30 days", "90 days", "1 year"], why: "Same as chats" },
];

const searches: DataView["searches"] = [];

const getData: Computed = (): DataView => ({
  retention: RETENTION,
  holds: (D.holds as HoldTuple[]).map((h, i) => ({ id: `h${String(i)}`, hold: h[0], covers: h[1], since: h[2], requestedBy: h[3] })),
  searches,
  dsr: (D.dsr as DsrTuple[]).map((r) => ({ id: r[0], type: r[1], from: r[2], received: r[3], due: r[4], status: r[5] })),
  people: D.U.map((u) => ({ id: u.id, label: `${u.name} · ${u.status}` })),
});

const updateRetention: Computed = (ctx): RetentionRow => {
  const r = RETENTION.find((x) => x.id === ctx.params.retentionId);
  if (!r) throw new Problem(404, "not_found", "No such retention rule.");
  const { keep = "" } = bodyOf<RetentionUpdate>(ctx);
  if (!r.options.includes(keep)) throw new Problem(422, "option", "Choose one of the listed periods.");
  // The options list starts at the legal floor, so a shorter period cannot be picked (I-11).
  r.keep = keep;
  return r;
};

const createHold: Computed = (ctx): ActionResult => {
  const b = bodyOf<HoldCreate>(ctx);
  if (!b.name?.trim() || !b.covers?.trim()) throw new Problem(422, "missing", "Name the hold and say who it covers.");
  (D.holds as HoldTuple[]).unshift([b.name.trim(), b.covers.trim(), "Today", personName(D.me.id)]);
  return ok("Legal hold created · nothing it covers can be deleted");
};

const requestSearch: Computed = (ctx): ActionResult => {
  const b = bodyOf<SearchRequest>(ctx);
  if (!b.who?.trim() && !b.keywords?.trim()) throw new Problem(422, "scope", "Give people, a group or keywords to search for.");
  searches.unshift({ id: `es${String(searches.length + 1)}`, who: b.who?.trim() || "Anyone", keywords: b.keywords?.trim() || "—", dates: b.dates || "Last 90 days", status: "Waiting for second approver" });
  return ok("Search request sent for second approval");
};

const erasePersonData: Computed = (ctx): ActionResult => {
  const { personId } = bodyOf<EraseRequest>(ctx);
  const p = D.U.find((u) => u.id === personId);
  if (!p) throw new Problem(404, "not_found", "Choose a person.");
  if (p.id === D.me.id) throw new Problem(409, "self", "You cannot erase your own data from here.");
  const dsr = D.dsr as DsrTuple[];
  const id = `DSR-${String(143 + dsr.length - 3).padStart(4, "0")}`;
  dsr.unshift([id, "Erasure", `${p.name} (requested by admin)`, "Today", "In 14 days", "Waiting for second approver"]);
  return ok(`Erasure ${id} scheduled · needs a second approver`);
};

const NOTIFY: NotificationRow[] = [
  { id: "critical", event: "Critical platform alerts", email: true, teams: true, sms: true },
  { id: "guardrail", event: "Guardrail blocks above normal", email: true, teams: true, sms: false },
  { id: "queue", event: "Approval queue waiting over 1 hour", email: false, teams: true, sms: false },
  { id: "budget", event: "Budget thresholds", email: true, teams: false, sms: false },
  { id: "weekly", event: "Weekly value summary", email: true, teams: false, sms: false },
];

const updateNotification: Computed = (ctx): NotificationRow => {
  const r = NOTIFY.find((x) => x.id === ctx.params.notificationId);
  if (!r) throw new Problem(404, "not_found", "No such alert type.");
  const b = bodyOf<NotificationUpdate>(ctx);
  const next = { ...r, ...b };
  if (r.id === "critical" && !next.email && !next.teams && !next.sms) throw new Problem(409, "required", "Critical platform alerts must go somewhere.");
  Object.assign(r, b);
  return r;
};

const WEBHOOKS = [
  { id: "w1", url: "https://siem.internal/hooks/utinix", events: "guardrail.block, audit.*", status: "Active" },
  { id: "w2", url: "https://itsm.internal/hooks/ai", events: "alert.raise, connector.error", status: "Active" },
];
const EVENTS = ["audit.*", "guardrail.block", "alert.raise", "connector.error", "assistant.published", "budget.threshold"];

const getApi: Computed = (): ApiView => ({
  examples: "GET  /admin/v1/users?status=active\nPOST /admin/v1/assistants/{id}/promote\nGET  /admin/v1/audit?from=2026-12-01",
  details: [
    { label: "Base URL", value: `https://${org.workspaceAddress}/admin/v1` },
    { label: "Auth", value: "OAuth client in your directory, admin role required" },
  ],
  webhooks: WEBHOOKS,
  eventTypes: EVENTS,
});

const addWebhook: Computed = (ctx): ActionResult => {
  const b = bodyOf<WebhookCreate>(ctx);
  const events = b.events ?? [];
  let url: URL;
  try {
    url = new URL((b.url ?? "").trim());
  } catch {
    throw new Problem(422, "url", "Give a full https:// address.");
  }
  if (url.protocol !== "https:") throw new Problem(422, "https", "Webhooks must use https.");
  if (!events.length) throw new Problem(422, "events", "Choose at least one event.");
  WEBHOOKS.push({ id: `w${String(WEBHOOKS.length + 1)}`, url: url.href, events: events.join(", "), status: "Active" });
  return ok("Webhook added · a signed test event was sent");
};

export const settingsHandlers: Record<string, Computed> = {
  "settings.getOrgSummary": (): OrgSummary => ({ settings: org }),
  "settings.updateOrgSettings": updateOrg,
  "settings.getEditionSummary": getEdition,
  "settings.contactSupport": contactSupport,
  "settings.askAboutSovereign": () => ok("Edition comparison sent to you by email"),
  "settings.getBranding": getBranding,
  "settings.updateBranding": updateBranding,
  "settings.createBanner": createBanner,
  "settings.getDataPrivacy": getData,
  "settings.updateRetention": updateRetention,
  "settings.createHold": createHold,
  "settings.requestSearch": requestSearch,
  "settings.erasePersonData": erasePersonData,
  "settings.listNotifications": (): ListResponse<NotificationRow> => ({ items: NOTIFY, total: NOTIFY.length }),
  "settings.updateNotification": updateNotification,
  "settings.getApi": getApi,
  "settings.addWebhook": addWebhook,
};
