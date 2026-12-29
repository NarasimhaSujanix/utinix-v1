// Workflows (prototype p10): the step builder, templates, runs as timelines, tasks with people
// and start forms, answered from the shared demo model.
import type { ActionResult } from "../../api/types/common";
import type {
  StartForm,
  WfReassign,
  WfRunDetail,
  WfRunRow,
  WfStep,
  WfStepAdd,
  WfStepType,
  WfStepUpdate,
  WfTestResult,
  WfTransfer,
  WorkflowCreate,
  WorkflowDetail,
  WorkflowRow,
  WorkflowSettingsUpdate,
  WorkflowTemplate,
  WorkflowsOverview,
} from "../../api/types/workflows";
import { D, personName } from "../model/db";
import { Problem, bodyOf, type Computed } from "./types";

interface Wf {
  id: string; name: string; dept: string; owner: string; status: string; ver: number; runs: number; onTime: number;
  avg: string; sla: string; starts: string; desc: string; steps: WfStep[];
  settings?: WorkflowDetail["settings"];
}
/** id, wf, started, by, branch, at (step index on that path), status, due, note */
type RunTuple = [string, string, string, string, string, number, string, string, string];
/** id, run, step, role, user, due, state */
type TaskTuple = [string, string, string, string, string, string, string];
/** name, wf, fields, who, started, status */
type FormTuple = [string, string, string, string, number, string];
type AgentTuple = [string, string, string, string, number, string, string, number, number, number, string];

const wfs = () => D.wfs as Wf[];
const runs = () => D.wfRuns as RunTuple[];
const tasks = () => D.wfTasks as TaskTuple[];
const forms = () => D.wfForms as FormTuple[];
const agentsA = () => D.agentsA as AgentTuple[];
const ok = (message: string): ActionResult => ({ ok: true, message });
const ALV: Record<number, string> = { 1: "Suggest", 2: "Approve each action", 3: "Approve the plan", 4: "Scheduled, within limits" };

const DESIG = ["Lineman", "Junior Engineer (JE)", "Assistant Engineer (AE)", "Executive Engineer (EE)", "Superintending Engineer (SE)", "Section officer", "Revenue officer", "Accounts officer", "Public Information Officer (PIO)", "Tender committee member", "Tender committee chair", "HR officer", "Vigilance officer", "Law officer", "Deputy General Manager (HR)", "Deputy General Manager (Finance)"];
const NAMES: Record<WfStepType, string> = { trigger: "Trigger", ai: "AI step", agent: "Run an agent", action: "System action", approval: "Approval", human: "Task for a person", cond: "Condition", wait: "Wait or deadline", notify: "Notify" };

let seq = 0;
const nextId = () => {
  if (!seq) {
    const walk = (s: WfStep[]): number[] => s.flatMap((x) => [Number(x.id.slice(1)) || 0, ...walk(x.yes ?? []), ...walk(x.no ?? [])]);
    seq = Math.max(0, ...wfs().flatMap((w) => walk(w.steps)));
  }
  seq += 1;
  return `s${String(seq)}`;
};
const S_ = (t: WfStepType, name: string, c: Partial<WfStep> = {}): WfStep => ({ id: nextId(), t, name, ...c });

function wf(id: string): Wf {
  const w = wfs().find((x) => x.id === id);
  if (!w) throw new Problem(404, "not_found", "No such workflow.");
  return w;
}
const count = (steps: WfStep[]): number => steps.reduce((n, s) => n + 1 + (s.t === "cond" ? count(s.yes ?? []) + count(s.no ?? []) : 0), 0);
const linear = (steps: WfStep[], br: string): WfStep[] => steps.flatMap((s) => (s.t === "cond" ? [s, ...linear((br === "no" ? s.no : s.yes) ?? [], br)] : [s]));
function find(steps: WfStep[], id: string): { s: WfStep; arr: WfStep[]; i: number } | null {
  for (let i = 0; i < steps.length; i++) {
    const s = steps[i];
    if (!s) continue;
    if (s.id === id) return { s, arr: steps, i };
    if (s.t === "cond") {
      const r = find(s.yes ?? [], id) ?? find(s.no ?? [], id);
      if (r) return r;
    }
  }
  return null;
}

const row = (w: Wf): WorkflowRow => ({
  id: w.id, name: w.name, department: w.dept, ownerId: w.owner, owner: personName(w.owner), status: w.status, version: w.ver,
  runs: w.runs, onTime: w.onTime, avg: w.avg, sla: w.sla, starts: w.starts, description: w.desc, stepCount: count(w.steps),
});
function runRow(r: RunTuple): WfRunRow {
  const w = wf(r[1]);
  const path = linear(w.steps, r[4]);
  return { id: r[0], workflowId: w.id, workflow: w.name, started: r[2], startedBy: r[3], nowAt: r[5] >= path.length ? "Finished" : (path[r[5]]?.name ?? ""), due: r[7], status: r[6], note: r[8] };
}
const problem = (s: string) => /Overdue|Failed|guardrail/.test(s);

const extraTemplates: [string, string, string, () => WfStep[]][] = [
  ["Staff grievance routing", "HR", "Route staff grievances to the right officer with deadlines.", () => [S_("trigger", "Grievance submitted", { kind: "Start form", detail: "Staff grievance form" }), S_("ai", "Classify the grievance", { task: "Classify", asst: "HR Policy Assistant", out: "Pay and allowances, transfer, leave, promotion, conduct, other", conf: 85 }), S_("human", "HR officer examines", { who: "HR officer", sla: "7 days" }), S_("approval", "Decide the grievance", { who: "Deputy General Manager (HR)", sla: "7 days" }), S_("notify", "Tell the employee", { ch: "Workspace", to: "Employee" })]],
  ["Planned shutdown notice", "Operations", "Notices to affected consumers after the EE approves the shutdown.", () => [S_("trigger", "Shutdown planned", { kind: "Event from outage management system", detail: "Planned maintenance" }), S_("approval", "Approve the shutdown", { who: "Executive Engineer (EE)", sla: "1 day" }), S_("action", "Find affected consumers", { sys: "GIS and network data", op: "Read", as: "Service identity · operations-workflows" }), S_("agent", "Draft and send notices", { agent: "ag10" }), S_("notify", "Remind on the day", { ch: "SMS", to: "Affected consumers" })]],
  ["Legal notice handling", "Legal", "Read the notice, find the case, draft a reply for the law officer.", () => [S_("trigger", "Legal notice received", { kind: "New item in e-Office inbox", detail: "Legal cell inbox" }), S_("ai", "Read the notice", { task: "Extract fields", asst: "Lens document reader", out: "Sender, matter, consumer or contract, reply deadline" }), S_("action", "Find the matter in the case register", { sys: "Legal case register", op: "Read", as: "Starter" }), S_("ai", "Draft a reply for the law officer", { task: "Draft", asst: "Letter and Circular Drafter", out: "Draft reply with references" }), S_("approval", "Law officer approves", { who: "Law officer", sla: "3 days" }), S_("action", "Send and file", { sys: "NIC e-Office", op: "Dispatch letter", as: "Approver" })]],
  ["Consumer category change", "Commercial", "Check use of premises, inspect, approve and change the tariff category.", () => [S_("trigger", "Category change requested", { kind: "Start form or consumer portal", detail: "Category change form" }), S_("ai", "Read the request and proof of use", { task: "Extract fields", asst: "Lens document reader", out: "Present and requested category, proof of use" }), S_("human", "Inspect the premises", { who: "Junior Engineer (JE)", sla: "7 days" }), S_("approval", "Approve the new category", { who: "Assistant Engineer (AE)", sla: "2 days" }), S_("action", "Change the tariff category", { sys: "SAP IS-U", op: "Change rate category", as: "Approver" }), S_("notify", "Tell the consumer", { ch: "SMS", to: "Consumer" })]],
];
// Templates are fixed at the prototype's sixteen workflows plus four extras, like the mockup.
const BASE = 16;
const templates = (): WorkflowTemplate[] => [
  ...wfs().slice(0, BASE).map((w, index) => ({ index, name: w.name, department: w.dept, description: `${(w.desc.split(". ")[0] ?? "").replace(/\.$/, "")}.`, steps: count(w.steps) })),
  ...extraTemplates.map(([name, department, description, make], i) => ({ index: BASE + i, name, department, description, steps: make().length })),
];
const clone = (st: WfStep[]): WfStep[] => st.map((s) => ({ ...s, id: nextId(), ...(s.t === "cond" ? { yes: clone(s.yes ?? []), no: clone(s.no ?? []) } : {}) }));

function make(name: string, dept: string, ti: number): Wf {
  const base = ti >= 0 && ti < BASE ? wfs()[ti] : undefined;
  const extra = ti >= BASE ? extraTemplates[ti - BASE] : undefined;
  const steps = base ? clone(base.steps) : extra ? extra[3]() : [S_("trigger", "When this starts", { kind: "Start form", detail: "Choose a form" })];
  const w: Wf = {
    id: `wf${String(wfs().length + 1)}n`, name, dept, owner: D.me.id, status: "Draft", ver: 0, runs: 0, onTime: 0, avg: "—",
    sla: base?.sla ?? "Not set", starts: base?.starts ?? "Start form", desc: base?.desc ?? extra?.[2] ?? "New workflow. Add steps with +.", steps,
  };
  wfs().push(w);
  return w;
}

const DEFAULTS: Record<WfStepType, Partial<WfStep>> = {
  trigger: { kind: "Start form", detail: "Choose a form" },
  ai: { task: "Draft", asst: "", out: "Draft text" },
  agent: { agent: "ag1" },
  action: { sys: "ServiceNow", op: "Read", as: "Starter" },
  approval: { who: "Junior Engineer (JE)", sla: "2 days" },
  human: { who: "Lineman", sla: "3 days" },
  cond: { field: "Value from a step", op: "is", val: "Yes", yes: [], no: [] },
  wait: { dur: "1 day" },
  notify: { ch: "Workspace", to: "Starter" },
};

function detail(w: Wf): WorkflowDetail {
  const live = w.status === "Live" || w.status === "Pilot";
  return {
    ...row(w),
    steps: w.steps,
    runList: runs().filter((r) => r[1] === w.id).map(runRow),
    versions: Array.from({ length: Math.min(w.ver, 4) }, (_, i) => ({
      version: w.ver - i, published: ["Dec 9", "Nov 21", "Oct 30", "Sep 18"][i] ?? "", by: personName(w.owner),
      change: ["Second approver above limit", "Deadline changed to working days", "Added the AI document check", "First version"][i] ?? "", running: i === 0 && live,
    })),
    publishChecks: [
      ["A test run passed on this draft", "Pass"], ["Every system change has an approval step before it", "Pass"], ["Every AI step has guardrails and a fallback to a person", "Pass"],
      ["Every task and approval has a deadline and escalation", "Pass"], ["Approvers exist in every office that can start it", "Pass"], ["Department head sign-off (changes data in SAP IS-U)", "Pending review"],
    ].map(([label = "", result = ""]) => ({ label, result })),
    settings: (w.settings ??= { paused: false, workingDays: true, notifyOwner: true, retention: "3 years", identity: `${w.dept.toLowerCase().replace(/\s+/g, "-")}-workflows` }),
    options: {
      triggers: ["Start form", "Start form or consumer portal", "Schedule", "New document in a collection", "New item in e-Office inbox", "Email to a mailbox", "Event from CRM / call centre", "Event from ServiceNow", "Event from HRMS", "Event from SAP IS-U", "Event from outage management system", "Event from MDM or an agent", "Webhook from another system"],
      aiTasks: ["Extract fields", "Classify", "Check against a checklist", "Draft", "Summarise", "Translate"],
      assistants: ["Lens document reader", ...D.assistants.map((a) => a.name)],
      agents: agentsA().map((a) => ({ id: a[0], name: a[1], level: a[4], levelLabel: ALV[a[4]] ?? "", tools: a[10] })),
      systems: ["SAP IS-U", "Billing DB replica", "Meter data management", "GIS and network data", "Outage management system", "NIC e-Office", "Legal case register", "Rooftop solar portal", "ServiceNow", "ERP", "SMS gateway", "HRMS"],
      runsAs: ["Starter", "Approver", "Service identity · commercial-workflows", "Service identity · revenue-workflows", "Service identity · operations-workflows", "Service identity · finance-workflows", "Service identity · hr-workflows"],
      designations: DESIG,
      tests: ["is", "is empty", "is one of", "more than", "less than"],
      channels: ["SMS", "Email", "SMS and email", "SMS and printed letter", "Teams", "Workspace", "NIC e-Office"],
    },
  };
}

const PPL = ["u3", "u4", "u9", "u11", "u8", "u5"];
function getRun(id: string): WfRunDetail {
  const r = runs().find((x) => x[0] === id);
  if (!r) throw new Problem(404, "not_found", "No such run.");
  const w = wf(r[1]);
  const path = linear(w.steps, r[4]);
  const at = Math.min(r[5], path.length);
  const now = r[6];
  const done = (s: WfStep, i: number) =>
    s.t === "trigger" ? `From ${r[3]}`
      : s.t === "ai" ? `${s.out ?? ""} · confidence ${String(92 + (i % 6))}% · guardrails pass`
      : s.t === "agent" ? "Agent run R-2288 · within limits"
      : s.t === "action" ? `${s.sys ?? ""} · ${s.op ?? ""} · as ${s.as ?? ""}`
      : s.t === "approval" ? `Approved by ${personName(PPL[i % PPL.length] ?? "u3")} · “Checked, in order.”`
      : s.t === "human" ? `Done by ${personName(PPL[(i + 1) % PPL.length] ?? "u4")}`
      : s.t === "cond" ? `Answer: ${r[4] === "yes" ? "Yes" : "No"}`
      : s.t === "wait" ? `Waited ${s.dur ?? ""}`
      : `${s.ch ?? ""} sent to ${s.to ?? ""}`;
  const timeline = path.map((s, i) => {
    const state = i < at ? "done" as const : i === at ? (problem(now) ? "bad" as const : "cur" as const) : "todo" as const;
    const text = state === "done" ? done(s, i) : state === "cur" ? [now, s.who, r[7] ? `due ${r[7]}` : ""].filter(Boolean).join(" · ") : state === "bad" ? (r[8] || now) : "Not started";
    const link = state !== "done" ? null : s.t === "ai" ? { label: "trace", to: "/monitoring/traces" } : s.t === "agent" ? { label: "R-2288", to: "/agentrun/R-2288" } : null;
    return { name: s.name, type: NAMES[s.t], state, detail: s.t === "agent" && link ? "Agent run within limits" : text, link };
  });
  return {
    ...runRow(r),
    stats: [
      { label: "Steps done", value: `${String(at)} of ${String(path.length)}`, tone: "pri", icon: "act" },
      { label: "Due", value: r[7], tone: now === "Overdue" ? "err" : "ok", icon: "clock" },
      { label: "People involved", value: String(path.filter((s) => s.t === "approval" || s.t === "human").length), tone: "warn", icon: "user" },
      { label: "AI cost", value: `₹ ${String(8 + path.filter((s) => s.t === "ai" || s.t === "agent").length * 6)}`, tone: "sec", icon: "bar" },
    ],
    timeline,
    taskId: tasks().find((t) => t[1] === r[0])?.[0] ?? null,
    canStop: !/Completed|guardrail|Stopped/.test(now),
    canRemind: /Waiting|Overdue/.test(now),
    canRetry: now === "Failed",
  };
}
function run(id: string): RunTuple {
  const r = runs().find((x) => x[0] === id);
  if (!r) throw new Problem(404, "not_found", "No such run.");
  return r;
}

export const workflowHandlers: Record<string, Computed> = {
  "workflows.getWorkflowsOverview": (): WorkflowsOverview => {
    const att = runs().filter((r) => problem(r[6]));
    return {
      stats: [
        { label: "Live workflows", value: String(wfs().filter((w) => w.status === "Live").length), tone: "pri", icon: "flow" },
        { label: "Runs in 30 days", value: "1,506", tone: "sec", icon: "act" },
        { label: "Finished on time", value: "93%", tone: "ok", icon: "clock" },
        { label: "Tasks with people", value: String(tasks().length), tone: "warn", icon: "user" },
        { label: "Need attention", value: String(att.length), tone: "err", icon: "alert" },
      ],
      attention: att.map(runRow),
      onTime: wfs().filter((w) => w.runs).map((w) => ({ label: w.name, value: `${String(w.onTime)}% · ${String(w.runs)} runs`, pct: w.onTime })),
      rules: ["Owner and version for every change; publishing needs a clean test run", "Approvers chosen by designation from the starter’s office", "Any change to a system needs an approval step first", "Guardrails on every AI step; unsure results go to a person", "Deadlines with reminders and escalation", "Every step in the audit log"],
    };
  },
  "workflows.listWorkflows": () => ({ items: wfs().map(row), total: wfs().length, statuses: ["All", "Live", "Pilot", "In review", "Draft"], departments: (D.agentPolicy as { depts: string[] }).depts }),
  "workflows.createWorkflow": (ctx) => {
    const b = bodyOf<WorkflowCreate>(ctx);
    return row(make((b.name ?? "").trim() || "Untitled workflow", b.department ?? "Commercial", b.template ?? -1));
  },
  "workflows.listWorkflowTemplates": () => {
    const items = templates();
    return { items, total: items.length };
  },
  "workflows.getWorkflow": (ctx) => detail(wf(ctx.params.workflowId ?? "")),
  "workflows.updateWorkflow": (ctx) => {
    const w = wf(ctx.params.workflowId ?? "");
    const b = bodyOf<WorkflowSettingsUpdate>(ctx);
    const s = detail(w).settings;
    if (b.sla !== undefined) w.sla = b.sla;
    if (b.paused !== undefined) s.paused = b.paused;
    if (b.workingDays !== undefined) s.workingDays = b.workingDays;
    if (b.notifyOwner !== undefined) s.notifyOwner = b.notifyOwner;
    if (b.retention !== undefined) s.retention = b.retention;
    return ok(b.paused ? "New runs paused · runs already started finish" : "Saved");
  },
  "workflows.addWorkflowStep": (ctx) => {
    const w = wf(ctx.params.workflowId ?? "");
    const b = bodyOf<WfStepAdd>(ctx);
    const t = b.type ?? "notify";
    if (t === "trigger") throw new Problem(422, "one_trigger", "A workflow has one trigger.");
    const at = b.at ?? "root";
    let arr = w.steps;
    if (at !== "root") {
      const [cid = "", br] = at.split(".");
      const c = find(w.steps, cid)?.s;
      if (c?.t !== "cond") throw new Problem(422, "bad_place", "No such branch.");
      arr = br === "no" ? (c.no ??= []) : (c.yes ??= []);
    }
    const def: Partial<WfStep> = structuredClone(DEFAULTS[t]);
    if (t === "ai") def.asst = D.assistants[0]?.name ?? "Lens document reader";
    const s = S_(t, `New ${NAMES[t].toLowerCase()}`, def);
    arr.splice(Math.max(0, Math.min(b.index ?? arr.length, arr.length)), 0, s);
    return s;
  },
  "workflows.updateWorkflowStep": (ctx) => {
    const w = wf(ctx.params.workflowId ?? "");
    const f = find(w.steps, ctx.params.stepId ?? "");
    if (!f) throw new Problem(404, "not_found", "No such step.");
    const b = bodyOf<WfStepUpdate>(ctx);
    if (b.name !== undefined && !b.name.trim()) throw new Problem(422, "name_required", "A step needs a name.");
    Object.assign(f.s, b);
    return ok("Step saved to the draft");
  },
  "workflows.deleteWorkflowStep": (ctx) => {
    const w = wf(ctx.params.workflowId ?? "");
    const f = find(w.steps, ctx.params.stepId ?? "");
    if (!f) throw new Problem(404, "not_found", "No such step.");
    if (f.s.t === "trigger") throw new Problem(409, "trigger_required", "The trigger cannot be deleted.");
    f.arr.splice(f.i, 1);
    return ok("Step deleted");
  },
  "workflows.testWorkflow": (ctx): WfTestResult => {
    const path = linear(wf(ctx.params.workflowId ?? "").steps, "yes");
    return {
      steps: path.map((s) => ({ name: s.name, type: s.t, result: s.t === "ai" || s.t === "agent" ? "Pass" : "Done" })),
      passed: true,
      summary: `${String(path.length)} steps · 38 s · no guardrail blocks · every change had an approval before it. You can publish.`,
    };
  },
  "workflows.publishWorkflow": (ctx) => {
    const w = wf(ctx.params.workflowId ?? "");
    const live = w.status === "Live" || w.status === "Pilot";
    if (!live) w.status = "In review";
    return ok(live ? `v${String(w.ver + 1)} sent for sign-off · v${String(w.ver)} keeps running until then` : "Sent for sign-off · goes live when approved");
  },
  "workflows.restoreWorkflowVersion": (ctx) => ok(`v${ctx.params.version ?? ""} restored as a draft`),
  "workflows.transferWorkflow": (ctx) => {
    const to = bodyOf<WfTransfer>(ctx).ownerId ?? "";
    if (!D.people[to]) throw new Problem(422, "owner_required", "Pick the new owner.");
    return ok(`Ownership transfer to ${personName(to)} sent for approval`);
  },
  "workflows.listWorkflowRuns": () => ({ items: runs().map(runRow), total: runs().length, filters: ["All", "Running", "Waiting", "Problems", "Completed"] }),
  "workflows.getWorkflowRun": (ctx) => getRun(ctx.params.runId ?? ""),
  "workflows.stopWorkflowRun": (ctx) => {
    const r = run(ctx.params.runId ?? "");
    r[6] = "Stopped";
    r[8] = `Stopped by ${D.me.name}`;
    return ok("Run stopped");
  },
  "workflows.remindWorkflowRun": () => ok("Reminder sent"),
  "workflows.retryWorkflowRun": (ctx) => {
    const r = run(ctx.params.runId ?? "");
    if (r[6] !== "Failed") throw new Problem(409, "not_failed", "Only a failed step can be retried.");
    r[6] = "Running";
    r[8] = "";
    return ok("Step retried · ERP responded");
  },
  "workflows.listWorkflowTasks": () => {
    const all = tasks().map(([id, runId, step, role, userId, due, state]) => ({
      id, runId, step, role, userId, userName: personName(userId), due, state,
      workflow: wfs().find((w) => w.id === runs().find((r) => r[0] === runId)?.[1])?.name ?? "",
    }));
    return {
      items: all, total: all.length,
      stats: [
        { label: "Open tasks", value: String(all.length), tone: "pri", icon: "user" },
        { label: "Due in 24 hours", value: String(all.filter((t) => /Today|tomorrow/.test(t.due + t.state)).length), tone: "warn", icon: "clock" },
        { label: "Overdue", value: String(all.filter((t) => t.state === "Overdue").length), tone: "err", icon: "alert" },
        { label: "Average time to act", value: "1.4 days", tone: "ok", icon: "act" },
      ],
    };
  },
  "workflows.remindWorkflowTasks": () => ok(`Reminders sent to ${String(new Set(tasks().map((t) => t[4])).size)} people`),
  "workflows.remindWorkflowTask": (ctx) => {
    const t = tasks().find((x) => x[0] === ctx.params.taskId);
    if (!t) throw new Problem(404, "not_found", "No such task.");
    return ok(`Reminder sent to ${personName(t[4])}`);
  },
  "workflows.reassignWorkflowTask": (ctx) => {
    const t = tasks().find((x) => x[0] === ctx.params.taskId);
    if (!t) throw new Problem(404, "not_found", "No such task.");
    const b = bodyOf<WfReassign>(ctx);
    if (!b.assignee || !D.people[b.assignee]) throw new Problem(422, "assignee_required", "Pick who should take the task.");
    if (b.assignee === t[4]) throw new Problem(409, "same_person", "The task is already with this person.");
    t[4] = b.assignee;
    return ok("Task reassigned · both people told");
  },
  "workflows.listStartForms": () => {
    const items: StartForm[] = forms().map(([name, wid, fields, who, started, status], index) => ({ index, name, workflowId: wid, workflow: wf(wid).name, fields: fields.split(", "), who, started, status }));
    return { items, total: items.length };
  },
};
