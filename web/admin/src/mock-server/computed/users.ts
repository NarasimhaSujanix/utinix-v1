// Users & access: the users list, invitations, CSV import, the create-and-onboard wizard and a
// person's page (prototype p8, p1, p16, p17), answered from the shared demo model.
import type {
  Activation,
  CreateOptions,
  ExtensionRequest,
  LocalUserCreate,
  UserDetail,
  UserImport,
  UserImportResult,
  UserInvite,
  UserRow,
  UsersView,
  UserUpdate,
} from "../../api/types/access";
import type { ActionResult } from "../../api/types/common";
import { CROSS, gDept, groupsByDept, ugroups } from "../model/access";
import { D, audOf, db, personName, type Person } from "../model/db";
import { Problem, bodyOf, slug, type Computed } from "./types";

/** Fields only local accounts carry. */
type LocalPerson = Person & { agency?: string; expiry?: string; sponsor?: string; method?: string; empId?: string; tpl?: string };
const ok = (message: string): ActionResult => ({ ok: true, message });
const roles = () => (D.roles as [string, string, number, number[]][]).map((r) => r[0]);

function person(id: string): LocalPerson {
  const u = D.people[id];
  if (!u) throw new Problem(404, "not_found", `No user ${id}.`);
  return u;
}

const row = (u: LocalPerson): UserRow => ({
  id: u.id,
  name: u.name,
  email: u.email,
  department: u.dept,
  office: u.office,
  grade: u.grade,
  source: u.src === "Local" ? "Local" : "Directory",
  expires: u.src === "Local" ? (u.expiry ?? null) : null,
  role: u.role,
  lastActive: u.last,
  status: u.status,
  mfa: u.mfa,
  groups: ugroups(u),
});

const listUsers: Computed = (): UsersView => {
  const items = D.U.map(row);
  const local = items.filter((u) => u.source === "Local").length;
  return {
    items,
    total: items.length,
    stats: [
      { label: "From the directory", value: "6,940", tone: "pri", icon: "users" },
      { label: "Local accounts", value: (212 + local).toLocaleString("en-IN"), tone: "warn", icon: "user" },
      { label: "Signed in with a second factor", value: "98.6%", tone: "ok", icon: "check" },
      { label: "Local accounts expiring in 30 days", value: "14", tone: "sec", icon: "clock" },
    ],
    departments: [...db.DEPTS],
    groups: D.groups.map((g) => ({ name: g[0], department: gDept(g[0]) })),
    roles: roles(),
  };
};

const EMAIL = /^\S+@\S+\.\S+$/;
const nameFromEmail = (e: string) =>
  (e.split("@")[0] ?? "").split(/[._-]/).filter(Boolean).map((w) => (w[0] ?? "").toUpperCase() + w.slice(1)).join(" ");
const initials = (name: string) => name.split(" ").map((w) => w[0] ?? "").join("").slice(0, 2);
const nextId = () => `u${String(D.U.length + 1)}`;

const inviteUsers: Computed = (ctx): ActionResult => {
  const b = bodyOf<UserInvite>(ctx);
  const emails = (b.emails ?? []).map((e) => e.trim()).filter(Boolean);
  if (!emails.length) throw new Problem(422, "emails_required", "Add at least one email.");
  const bad = emails.find((e) => !EMAIL.test(e));
  if (bad) throw new Problem(422, "invalid_email", `Not an email: ${bad}`);
  const g = D.groups.find((x) => x[0] === b.group);
  if (!g) throw new Problem(422, "unknown_group", "Pick a group.");
  const role = roles().includes(b.role ?? "") ? (b.role ?? "Member") : "Member";
  let n = 0;
  for (const e of emails) {
    if (D.U.some((u) => u.email.toLowerCase() === e.toLowerCase())) continue;
    const id = nextId();
    const name = nameFromEmail(e);
    const dept = gDept(g[0]) === CROSS ? "IT" : gDept(g[0]);
    const u: Person = { id, name, short: initials(name), email: e, dept, office: g[3], grade: "—", role, groups: g[0], last: "—", status: "Invited", mfa: false, color: ["#DCDADA", "#3F3B3B"], src: "Directory" };
    D.U.push(u);
    D.people[id] = u;
    if (role !== "Member") D.roleAssign.push([id, role, `Department: ${dept}`, "Mar 2027"]);
    n++;
  }
  return ok(n ? `Invited ${String(n)} · they appear as Invited until first sign-in` : "They are already users");
};

/** The prototype's sample file: three ready rows and two that are skipped. */
const SAMPLE: { name: string; contact: string; dept?: string | undefined }[] = [
  { name: "Gopal Behera", contact: "gopal.b@agency.example" },
  { name: "Lipika Sahu", contact: "+91 98•••• 4410" },
  { name: "Manas Rout", contact: "manas.r@agency.example" },
  { name: "Priya Sen", contact: "priya.sen@utility.example" },
  { name: "R. Das", contact: "—" },
];

function checkRows(rows: { name: string; contact: string }[]) {
  return rows.map((r, i) => {
    const exists = D.U.some((u) => u.email.toLowerCase() === r.contact.toLowerCase());
    const reachable = EMAIL.test(r.contact) || /\d{4}$/.test(r.contact);
    const check = exists ? "Already in the directory – skipped" : !reachable ? "No email or mobile – fix and re-upload" : "Ready";
    return { row: i + 2, name: r.name, contact: r.contact, ready: check === "Ready", check };
  });
}

const importUsers: Computed = (ctx): UserImportResult => {
  const b = bodyOf<UserImport>(ctx);
  let parsed = SAMPLE;
  if (!b.sample) {
    const lines = (b.csv ?? "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    if (lines.length < 2) throw new Problem(422, "empty_file", "The file has no rows under the header.");
    parsed = lines.slice(1).map((l) => {
      const c = l.split(",").map((x) => x.trim());
      return { name: c[0] ?? "", contact: c[1] || c[2] || "—", dept: c[4] };
    });
  }
  const rows = checkRows(parsed);
  let created = 0;
  if (b.create) {
    for (const [i, r] of rows.entries()) {
      if (!r.ready) continue;
      const id = nextId();
      const email = EMAIL.test(r.contact) ? r.contact : `${slug(r.name)}@sms.local`;
      const u: LocalPerson = { id, name: r.name, short: initials(r.name), email, dept: parsed[i]?.dept ?? "Operations", office: "Sub-division 7", grade: "Contract", role: "Member", groups: "O&M-Field", last: "—", status: "Invited", mfa: false, color: ["#DCDADA", "#3F3B3B"], src: "Local", agency: "Meter reading agency (contract)", expiry: "31 Mar 2027", sponsor: "u10", method: EMAIL.test(r.contact) ? "Password + authenticator app" : "Mobile number + PIN", empId: "—", tpl: "Field staff (mobile only)" };
      D.U.push(u);
      D.people[id] = u;
      created++;
    }
  }
  return { rows, created };
};

const KINDS: CreateOptions["kinds"] = [
  { id: "staff", label: "Staff without an office account", note: "Field staff, new joiners before IT creates their account, offices not yet on the directory." },
  { id: "contract", label: "Contract or outsourced staff", note: "Meter readers, data-entry operators, call-centre agents from an agency. Needs a sponsor and an end date." },
  { id: "consultant", label: "Consultant or re-engaged officer", note: "Individuals on a fixed-term engagement. Needs a sponsor and an end date." },
];
const METHODS = [
  { label: "Password + authenticator app", note: "Recommended. Any authenticator app; a second factor at every new device." },
  { label: "Mobile number + PIN", note: "For field staff on shared or basic phones: a one-time code by SMS, then a 6-digit PIN." },
  { label: "Email one-time code", note: "A code by email at each sign-in. For occasional users." },
  { label: "Security key", note: "A FIDO2 key. Required for anyone given an admin role." },
];

const getCreateOptions: Computed = (): CreateOptions => ({
  kinds: KINDS,
  departments: [...db.DEPTS],
  offices: ["Corporate office", "Circle 2", "Division 4", "Sub-division 7", "Call centre"],
  sponsors: D.U.filter((u) => u.src === "Directory").map((u) => ({ id: u.id, name: u.name, department: u.dept, office: u.office })),
  templates: D.templates.map((t) => t[0]),
  groupsByDepartment: groupsByDept(D.groups.filter((g) => g[0] !== "Admins" && g[0] !== "Auditors")).map(([department, gs]) => ({ department, groups: gs.map((g) => g[0]) })),
  audiences: D.assistants.map((a) => ({ assistant: a.name, groups: [...audOf(a.id)] })),
  methods: METHODS,
  networks: ["Office networks and VPN", "Anywhere, with second factor", "Mobile app only"],
  sendBy: ["Email and SMS", "Email", "SMS", "Show it here (hand over in person)"],
});

const activation = (u: LocalPerson): Activation => ({
  userId: u.id,
  name: u.name,
  link: "https://ai.utility.example/activate/7Q2M-9XKD-4HRT",
  code: "482 917",
  sentTo: `${u.email}${(u.method ?? "").includes("PIN") || /\d/.test(u.email) ? " and by SMS" : ""}`,
});

const createLocalUser: Computed = (ctx) => {
  const b = bodyOf<LocalUserCreate>(ctx);
  const name = (b.name ?? "").trim();
  const email = (b.email ?? "").trim();
  const mobile = (b.mobile ?? "").trim();
  const kind = KINDS.find((k) => k.id === b.kind)?.id ?? "contract";
  if (!name) throw new Problem(422, "name_required", "Enter their name.");
  if (!EMAIL.test(email) && !/\d{10}/.test(mobile.replace(/\D/g, ""))) throw new Problem(422, "contact_required", "Enter an email or a 10-digit mobile number.");
  if (email && D.U.some((u) => u.email.toLowerCase() === email.toLowerCase())) throw new Problem(409, "email_taken", "Someone already has this email.");
  if (kind !== "staff" && !b.expires) throw new Problem(422, "end_date_required", "Set an end date for this account.");
  if (!D.people[b.sponsorId ?? ""]) throw new Problem(422, "sponsor_required", "Pick a sponsor.");
  const groups = (b.groups ?? []).filter((g) => D.groups.some((x) => x[0] === g) && g !== "Admins" && g !== "Auditors");
  const id = nextId();
  const u: LocalPerson = {
    id, name, short: initials(name), email: email || `${mobile.replace(/\D/g, "")}@sms.local`,
    dept: b.department ?? "Commercial", office: b.office ?? "Division 4",
    grade: kind === "contract" ? "Contract" : kind === "consultant" ? "Consultant" : "Staff",
    role: "Member", groups: groups.join(", "), last: "—", status: "Invited", mfa: false, color: ["#DCDADA", "#3F3B3B"], src: "Local",
    agency: (b.agency ?? "").trim() || "—",
    expiry: b.expires ? new Date(`${b.expires}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—",
    sponsor: b.sponsorId ?? "", method: b.method ?? METHODS[0]?.label ?? "", empId: (b.empId ?? "").trim() || "—", tpl: b.template ?? "Contract staff",
  };
  D.U.push(u);
  D.people[id] = u;
  return activation(u);
};

// ---------- one person ----------

const OWNS: Record<string, string[]> = { u1: ["Regulatory Library (assistant)", "Bill Explainer (assistant)", "Arrears follow-up (agent)", "Tariff orders and supply code (collection)"] };

function detail(u: LocalPerson): UserDetail {
  const local = u.src === "Local";
  const n = u.name.length;
  return {
    id: u.id,
    name: u.name,
    email: u.email,
    department: u.dept,
    office: u.office,
    grade: u.grade,
    source: local ? "Local" : "Directory",
    status: u.status,
    mfa: u.mfa,
    role: u.role,
    roles: roles(),
    groups: ugroups(u).map((g) => ({ id: slug(g), name: g })),
    local: local ? { empId: u.empId ?? "—", agency: u.agency ?? "—", sponsor: personName(u.sponsor ?? ""), expires: u.expiry ?? "—", method: u.method ?? "", template: u.tpl ?? "" } : null,
    manager: local ? null : personName("u2"),
    stats: [
      { label: "Questions (30 days)", value: 40 + n * 9 },
      { label: "Blocked by guardrails", value: n % 3 },
      { label: "Approvals given", value: n % 5 },
    ],
    owns: OWNS[u.id] ?? [],
    signIn: { method: local ? (u.method ?? "") : "Office account (Entra ID) + Microsoft Authenticator", lastSignIn: `${u.last} · 10.20.4.${String(n)}`, failed: n % 4 },
    devices: [
      { id: "d1", name: "Web · Chrome on Windows", kind: "Managed laptop", when: "now" },
      { id: "d2", name: "Mobile app · Android", kind: "Work profile", when: "Yesterday" },
    ],
    activity: [
      { when: "10:42", what: "Asked Regulatory Library about fixed charges", where: "Web workspace", result: "Answered", blocked: false },
      { when: "10:31", what: "Uploaded Tariff Order 2026-27.pdf to a chat", where: "Web workspace", result: "Allowed", blocked: false },
      { when: "09:58", what: "Asked about another consumer’s Aadhaar", where: "Web workspace", result: "Blocked · personal data", blocked: true },
      { when: "Yesterday", what: "Approved SMS batch (1,962)", where: "Agents", result: "Approved", blocked: false },
      { when: "Yesterday", what: "Signed in", where: "Mobile app", result: "Second factor ok", blocked: false },
    ],
    history: local
      ? [
          { when: "Dec 1", change: `Account created as local account; template “${u.tpl ?? "Contract staff"}” applied`, by: personName(u.sponsor ?? "") },
          { when: "Dec 1", change: `Activation link sent to ${u.email}`, by: "System" },
          { when: "Dec 2", change: "Activated; authenticator app set up", by: u.name },
        ]
      : [
          { when: "Mar 2024", change: "Joined via directory sync", by: "System" },
          { when: "Aug 2025", change: "Moved Division 4 → Corporate office; old groups removed, template re-applied", by: "Lifecycle" },
          { when: "Nov 28", change: `Role set to ${u.role}`, by: personName("u2") },
        ],
  };
}

const userParam = (ctx: Parameters<Computed>[0]) => person(ctx.params.userId ?? "");
const getUser: Computed = (ctx) => detail(userParam(ctx));

const updateUser: Computed = (ctx) => {
  const u = userParam(ctx);
  const b = bodyOf<UserUpdate>(ctx);
  if (b.role !== undefined) {
    if (!roles().includes(b.role)) throw new Problem(422, "unknown_role", "Pick a role.");
    u.role = b.role;
  }
  if (b.status !== undefined) {
    if (!["Active", "Suspended"].includes(b.status)) throw new Problem(422, "invalid_status", "Suspend or reactivate.");
    u.status = b.status;
  }
  return detail(u);
};

const localOnly = (u: LocalPerson) => {
  if (u.src !== "Local") throw new Problem(409, "directory_account", "Password and second factor are managed in the directory.");
};

export const users: Record<string, Computed> = {
  "access.listUsers": listUsers,
  "access.inviteUsers": inviteUsers,
  "access.importUsers": importUsers,
  "access.getCreateOptions": getCreateOptions,
  "access.createLocalUser": createLocalUser,
  "access.getUser": getUser,
  "access.updateUser": updateUser,
  "access.signOutEverywhere": (ctx) => ok(`${userParam(ctx).name} signed out everywhere`),
  "access.sendPasswordReset": (ctx) => { const u = userParam(ctx); localOnly(u); return ok(`Reset link sent to ${u.email}`); },
  "access.resetSecondFactor": (ctx) => { localOnly(userParam(ctx)); return ok("Second factor reset · set up again at next sign-in"); },
  "access.resendActivation": (ctx) => { const u = userParam(ctx); localOnly(u); return activation(u); },
  "access.requestExtension": (ctx) => {
    const u = userParam(ctx);
    localOnly(u);
    const b = bodyOf<ExtensionRequest>(ctx);
    if (!b.ends) throw new Problem(422, "end_date_required", "Pick the new end date.");
    return ok("Sent to the sponsor to confirm");
  },
  "access.endDeviceSession": (ctx) => { userParam(ctx); return ok("Session ended"); },
};
