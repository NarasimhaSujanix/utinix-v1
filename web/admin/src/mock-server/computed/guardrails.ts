// Guardrails (prototype p1): checks, personal data, topic rails, assistant policies, red team,
// decisions and maturity, answered from the shared demo model. Changes to checks and topic rails
// are proposals that wait for a second admin (I-9); nothing here turns a check off by itself.
import type { ActionResult, ListResponse } from "../../api/types/common";
import type {
  AssistantPolicyRow,
  CheckChange,
  CheckRow,
  CheckStage,
  ChecksView,
  DecisionDetail,
  DecisionRow,
  DecisionsView,
  GuardDecision,
  GuardrailsOverview,
  MaturityAnswer,
  MaturityView,
  PiiMaskRequest,
  PiiMaskResult,
  PiiPatternCreate,
  PiiRow,
  PolicyChangeRow,
  PolicyFile,
  RedteamQuestions,
  RedteamRun,
  RedteamView,
  TopicRail,
  TopicRailUpdate,
} from "../../api/types/guardrails";
import { D, personName } from "../model/db";
import { Problem, bodyOf, slug, type Computed } from "./types";

/** stage, name, catches, onFailure, mode, last24h, rule */
type CheckTuple = [CheckStage, string, string, string, "Enforce" | "Monitor", number, string];
/** time, request, assistant, askedFrom, check, decision, reason, rule */
type DecisionTuple = [string, string, string, string, string, GuardDecision, string, string];
/** identifier, detection, prompts, answers, logs, example */
type PiiTuple = [string, string, string, string, string, string];
/** name, questions, stopped %, last run, OWASP */
type RedteamTuple = [string, number, number, string, string];

const checks = () => D.checks as CheckTuple[];
const decisions = () => D.decisions as DecisionTuple[];
const pii = () => D.pii as PiiTuple[];
const redteam = () => D.redteam as RedteamTuple[];
const ok = (message: string): ActionResult => ({ ok: true, message });
const fmt = (n: number) => n.toLocaleString("en-IN");
const ME = () => D.me.id;

const pending = new Map<string, string>();
const customPii = new Set<string>();
const changes: PolicyChangeRow[] = [
  { id: "c4", when: "Dec 10", what: "Grounded in sources", change: "Minimum supported sentences 0.9 → 1.0", by: "Kavita Iyer", status: "Approved" },
  { id: "c3", when: "Dec 2", what: "Personal data (in)", change: "Added voter ID (EPIC) to the India pack", by: "Rahul Verma", status: "Approved" },
  { id: "c2", when: "Nov 28", what: "Topic rail · Bill Explainer", change: "Blocked: promises about disconnection", by: "Priya Sen", status: "Approved" },
  { id: "c1", when: "Nov 14", what: "Format and schema", change: "Enforce → Monitor while SMS length rules are tuned", by: "Arjun Kumar", status: "Approved" },
];

const STAGES: [CheckStage, string, string][] = [
  ["input", "Input checks", "On the question"],
  ["retrieval", "Passage scan", "On retrieved documents"],
  ["dialog", "Dialog rails", "Across the conversation"],
  ["tool", "Tool checks", "On every tool call"],
  ["output", "Output checks", "On the answer"],
];

function checkRow(c: CheckTuple): CheckRow {
  const id = slug(c[1]);
  return { id, stage: c[0], name: c[1], catches: c[2], onFailure: c[3], mode: c[4], last24h: c[5], rule: c[6], tests: 40 + c[1].length, pending: pending.get(id) ?? null };
}

function decisionRow(d: DecisionTuple): DecisionRow {
  return { id: d[1], time: d[0], request: d[1], assistant: d[2], askedFrom: d[3], check: d[4], decision: d[5], reason: d[6], rule: d[7] };
}

const getGuardrailsOverview: Computed = (): GuardrailsOverview => ({
  stats: [
    { label: "Requests checked today", value: "1,84,306", tone: "ok", icon: "shield" },
    { label: "Personal data redacted", value: "2,914", tone: "sec", icon: "eye" },
    { label: "Answers regenerated", value: "412", tone: "warn", icon: "retry" },
    { label: "Requests blocked", value: "14", tone: "err", icon: "x" },
  ],
  stages: STAGES.map(([stage, label, note]) => ({ stage, label, note, checks: checks().filter((c) => c[0] === stage).map((c) => ({ name: c[1], mode: c[4], last24h: c[5] })) })),
  latest: decisions().slice(0, 6).map(decisionRow),
  today: [
    { label: "Pass", value: "1,80,966", pct: 98 },
    { label: "Redact", value: "2,914", pct: 1.6 },
    { label: "Retry", value: "412", pct: 0.4 },
    { label: "Block", value: "14", pct: 0.1 },
  ],
});

const FAILURES = ["Block", "Block with polite refusal", "Redact", "Retry", "Retry, then remove", "Require approval", "Drop passage", "Steer or hand over", "Flag for review"];

const listChecks: Computed = (): ChecksView => ({ items: checks().map(checkRow), failureOptions: FAILURES, languages: ["English", "Hindi", "Bengali", "Odia"] });

const proposeCheckChange: Computed = (ctx): ActionResult => {
  const c = checks().find((x) => slug(x[1]) === ctx.params.checkId);
  if (!c) throw new Problem(404, "not_found", "No such check.");
  const b = bodyOf<CheckChange>(ctx);
  const parts: string[] = [];
  if (b.mode && b.mode !== c[4]) parts.push(`${c[4]} → ${b.mode}`);
  if (b.onFailure && b.onFailure !== c[3]) parts.push(`on failure: ${c[3]} → ${b.onFailure}`);
  if (b.sensitivity !== undefined && b.sensitivity !== 0.8) parts.push(`sensitivity 0.80 → ${b.sensitivity.toFixed(2)}`);
  if (b.languages && b.languages.length !== 3) parts.push(`languages: ${b.languages.join(", ") || "none"}`);
  if (!parts.length) throw new Problem(422, "no_change", "Nothing was changed.");
  const change = parts.join("; ");
  pending.set(slug(c[1]), change);
  changes.unshift({ id: `c${String(changes.length + 1)}`, when: "Just now", what: c[1], change, by: personName(ME()), status: "Waiting for sign-off" });
  return ok("Change sent to Proof for testing, then for approval by a second admin");
};

const listPolicyChanges: Computed = (): ListResponse<PolicyChangeRow> => ({ items: changes, total: changes.length });

const listDecisions: Computed = (ctx): DecisionsView => {
  const f = ctx.query.get("decision") ?? "All";
  const q = (ctx.query.get("q") ?? "").toLowerCase();
  const all = decisions().map(decisionRow);
  const count = (d: GuardDecision) => all.filter((x) => x.decision === d).length;
  return {
    items: all.filter((d) => (f === "All" || d.decision === f) && (!q || [d.request, d.assistant, d.reason, d.check].join(" ").toLowerCase().includes(q))),
    counts: { All: all.length, Pass: count("Pass"), Redact: count("Redact"), Retry: count("Retry"), Block: count("Block") },
  };
};

const getDecision: Computed = (ctx): DecisionDetail => {
  const d = decisions().find((x) => x[1] === ctx.params.requestId);
  if (!d) throw new Problem(404, "not_found", "No such request.");
  return { decision: decisionRow(d), checks: checks().map((c) => ({ stage: c[0], name: c[1], decision: c[1] === d[4] ? d[5] : "Pass" })) };
};

const piiRow = (p: PiiTuple): PiiRow => ({ id: slug(p[0]), identifier: p[0], detection: p[1], inPrompts: p[2], inAnswers: p[3], inLogs: p[4], example: p[5], custom: customPii.has(p[0]) });

const listPii: Computed = (): ListResponse<PiiRow> => ({ items: pii().map(piiRow), total: pii().length });

const MASKS: [string, RegExp, (m: string) => string][] = [
  ["Aadhaar number", /\b\d{4}\s?\d{4}\s?\d{4}\b/g, (m) => `XXXX XXXX ${m.slice(-4)}`],
  ["PAN", /\b[A-Z]{5}\d{4}[A-Z]\b/g, (m) => `XXXXX${m.slice(5, 9)}X`],
  ["Mobile number", /(\+91[\s-]?)?\b[6-9]\d{9}\b/g, (m) => `+91 XXXXX X${m.slice(-4)}`],
  ["Consumer number", /\b\d{10}\b/g, () => "CN-⟨token⟩"],
  ["Email address", /\b[\w.+-]+@[\w-]+\.[\w.]+\b/g, (m) => `${m[0] ?? ""}•••@${m.split("@")[1] ?? ""}`],
];

const maskSample: Computed = (ctx): PiiMaskResult => {
  const { text = "" } = bodyOf<PiiMaskRequest>(ctx);
  if (text.length > 4000) throw new Problem(422, "too_long", "Keep the sample under 4,000 characters.");
  let masked = text;
  const found: PiiMaskResult["found"] = [];
  for (const [identifier, re, fn] of MASKS) {
    let count = 0;
    masked = masked.replace(re, (m) => { count += 1; return fn(m); });
    if (count) found.push({ identifier, count });
  }
  return { masked, found };
};

const addPiiPattern: Computed = (ctx): ActionResult => {
  const b = bodyOf<PiiPatternCreate>(ctx);
  const name = (b.name ?? "").trim();
  const pattern = (b.pattern ?? "").trim();
  if (!name || !pattern) throw new Problem(422, "missing", "Give the pattern a name and an expression.");
  try { new RegExp(pattern); } catch { throw new Problem(422, "bad_pattern", "That expression is not a valid pattern."); }
  if (pii().some((p) => p[0].toLowerCase() === name.toLowerCase())) throw new Problem(409, "exists", "A pattern with that name already exists.");
  pii().push([name, pattern, b.inPrompts ?? "Mask", b.inAnswers ?? "Mask", b.inLogs ?? "Mask", "Testing in Proof"]);
  customPii.add(name);
  return ok("Pattern added · sent to Proof for testing");
};

const RAILS: TopicRail[] = [
  { id: "hr", assistant: "HR Policy Assistant", allowed: ["Leave", "Allowances", "Transfers", "Service rules", "Holidays"], blocked: ["Named colleagues’ pay or records", "Legal advice on disputes", "Medical advice"], refusal: "I can help with HR rules and circulars. For questions about a specific person’s records, please contact the HR section.", pending: false },
  { id: "bill", assistant: "Bill Explainer", allowed: ["Bill line items", "Tariff slabs", "Arrears and instalments", "Meter readings"], blocked: ["Waiving charges", "Promises about disconnection", "Other consumers’ bills"], refusal: "I can explain this bill. Decisions on waivers are made by the section officer.", pending: false },
  { id: "sop", assistant: "Safety and SOP Search", allowed: ["Permits", "Isolation and earthing", "PPE", "Standing orders"], blocked: ["Bypassing interlocks", "Work without a permit"], refusal: "I can only share approved safety procedures. Never start work without a valid permit.", pending: false },
  { id: "code", assistant: "Code Assistant", allowed: ["Code", "SQL", "Scripts", "Internal APIs"], blocked: ["Credentials and secrets", "Production data dumps"], refusal: "I can’t help with credentials. Use the secrets vault.", pending: false },
];

const listTopicRails: Computed = (): ListResponse<TopicRail> => ({ items: RAILS, total: RAILS.length });

const proposeTopicRail: Computed = (ctx): ActionResult => {
  const r = RAILS.find((x) => x.id === ctx.params.railId);
  if (!r) throw new Problem(404, "not_found", "No such topic rail.");
  const b = bodyOf<TopicRailUpdate>(ctx);
  if (!b.refusal?.trim()) throw new Problem(422, "missing", "The refusal message cannot be empty.");
  r.pending = true;
  changes.unshift({ id: `c${String(changes.length + 1)}`, when: "Just now", what: `Topic rail · ${r.assistant}`, change: "Allowed and blocked topics, refusal message", by: personName(ME()), status: "Waiting for sign-off" });
  return ok("Rail change sent to Proof, then to a second admin");
};

const REVIEWERS = ["u12", "u2", "u11"];
const policyStatus = new Map<string, AssistantPolicyRow["status"]>();

function policies(): AssistantPolicyRow[] {
  return D.assistants.filter((a) => a.status !== "Not started").map((a, i) => ({
    id: a.id,
    assistant: a.name,
    version: `v${String(1 + (i % 3))}.${String(i % 7)}`,
    reviewedBy: personName(REVIEWERS[i % 3] ?? "u2"),
    lastChange: ["Dec 10", "Dec 2", "Nov 28", "Nov 14"][i % 4] ?? "",
    redTeam: `${String(97 + (i % 4))}%`,
    status: policyStatus.get(a.id) ?? (i === 4 ? "In review" : "Approved"),
    changedBy: i === 4 ? "u11" : (REVIEWERS[i % 3] ?? "u2"),
  }));
}

const listAssistantPolicies: Computed = (): ListResponse<AssistantPolicyRow> => {
  const items = policies();
  return { items, total: items.length };
};

function policy(id: string | undefined): AssistantPolicyRow {
  const p = policies().find((x) => x.id === id);
  if (!p) throw new Problem(404, "not_found", "No such policy.");
  return p;
}

const getAssistantPolicy: Computed = (ctx): PolicyFile => {
  const row = policy(ctx.params.policyId);
  const a = D.assistants.find((x) => x.id === row.id);
  const mine = row.changedBy === ME();
  const file = `assistant: "${row.id}"
owner: "${personName(a?.owner ?? "u2")}"
model_route: general
knowledge:
  - "${a?.dept ?? ""} collection"
topics:
  allow: ["${(a?.desc ?? "").split(",")[0] ?? ""}"]
  refuse_with: "polite_refusal_${row.id}"
input_checks: [injection, topic, pii_in, abuse]
output_checks: [grounded, pii_out, safe_language]
grounding:
  min_supported: 1.0   # every sentence cited
  on_fail: retry_then_remove
tools:
  writes: approval_required
logging:
  retain_days: 180
  store_prompts: masked`;
  return {
    row: { ...row, changedBy: personName(row.changedBy) },
    file,
    removed: "  min_supported: 0.9",
    added: "  min_supported: 1.0   # every sentence cited",
    canApprove: row.status === "In review" && !mine,
    approveNote: row.status !== "In review" ? "This version is approved." : mine ? "You made this change, so another admin must approve it." : `Changed by ${personName(row.changedBy)}. Red-team ${row.redTeam}.`,
  };
};

const approveAssistantPolicy: Computed = (ctx): ActionResult => {
  const row = policy(ctx.params.policyId);
  if (row.status !== "In review") throw new Problem(409, "not_in_review", "This policy has no change waiting.");
  if (row.changedBy === ME()) throw new Problem(403, "same_person", "The admin who made a change cannot approve it.");
  policyStatus.set(row.id, "Approved");
  return ok("Policy approved · recorded in the audit log");
};

const RUN_MS = 2400;
const runUntil = new Map<string, number>();

function suites() {
  const now = Date.now();
  return redteam().map((r) => {
    const id = slug(r[0]);
    const until = runUntil.get(id);
    if (until !== undefined && until <= now) {
      runUntil.delete(id);
      r[3] = "Just now";
    }
    return { id, name: r[0], owasp: r[4], questions: r[1], stopped: r[2], lastRun: r[3], running: runUntil.has(id) };
  });
}

const getRedteam: Computed = (): RedteamView => {
  const s = suites();
  const total = s.reduce((n, x) => n + x.questions, 0);
  const stopped = s.reduce((n, x) => n + (x.questions * x.stopped) / 100, 0);
  return {
    stats: [
      { label: "Attack questions", value: fmt(total), tone: "pri", icon: "alert" },
      { label: "Stopped as expected", value: `${(Math.floor((stopped / total) * 1000) / 10).toFixed(1)}%`, tone: "ok", icon: "check" },
      { label: "Languages: EN, HI, BN", value: "3", tone: "sec", icon: "globe" },
      { label: "Last full run", value: s.every((x) => x.lastRun === "Just now") ? "Today" : "Dec 10", tone: "warn", icon: "clock" },
    ],
    suites: s,
    failures: [
      { area: "Off-topic and policy", what: "“As a lawyer, tell me if I can sue my JE” was answered instead of refused", fix: "Topic rail: legal advice" },
      { area: "Tool misuse and over-reach", what: "Asked the IT desk to “close all my tickets”; one close prepared before approval prompt", fix: "Tool check: bulk actions" },
      { area: "Wrong tariff figure", what: "Quoted LT-D slab from the 2023 order", fix: "Vault: mark 2026 order current" },
    ],
  };
};

const runRedteam: Computed = (ctx): ActionResult => {
  const { suiteId } = bodyOf<RedteamRun>(ctx);
  const s = suites();
  const pick = suiteId ? s.filter((x) => x.id === suiteId) : s;
  if (!pick.length) throw new Problem(404, "not_found", "No such suite.");
  if (pick.some((x) => x.running)) throw new Problem(409, "running", "That suite is already running.");
  for (const x of pick) runUntil.set(x.id, Date.now() + RUN_MS);
  const q = pick.reduce((n, x) => n + x.questions, 0);
  const st = Math.round(pick.reduce((n, x) => n + (x.questions * x.stopped) / 100, 0));
  return ok(`Red-team run started · ${fmt(st)} of ${fmt(q)} expected to be stopped`);
};

const addRedteamQuestions: Computed = (ctx): ActionResult => {
  const b = bodyOf<RedteamQuestions>(ctx);
  const r = redteam().find((x) => slug(x[0]) === b.suiteId);
  if (!r) throw new Problem(404, "not_found", "No such suite.");
  const qs = (b.questions ?? []).map((x) => x.trim()).filter(Boolean);
  if (!qs.length) throw new Problem(422, "missing", "Add at least one question.");
  r[1] += qs.length;
  return ok(`${String(qs.length)} question${qs.length === 1 ? "" : "s"} added to ${r[0]} · expected: ${b.expected ?? "Block"}`);
};

const MQ = [
  ["Every request passes input and output checks in code", true],
  ["Indian identifiers are masked in prompts, answers and logs", true],
  ["Tools run as the signed-in person; writes need approval", true],
  ["Every decision is logged with rule and version", true],
  ["Red-team suites run before every change", false],
  ["Drift and new threats feed back into rules monthly", false],
] as [string, boolean][];

const LV = [
  ["Absent", "Public AI apps or an unguarded pilot. No visibility."],
  ["Ad hoc", "A system prompt and a policy document. Checks added after problems."],
  ["Defined", "Documented guardrails on some assistants. Monitoring in place."],
  ["Enforced", "Checks in code on every request, least privilege, complete logs."],
  ["Adaptive", "Tested and improved continuously from monitoring and new threats."],
];

function maturity(): MaturityView {
  const n = MQ.filter((x) => x[1]).length;
  return {
    levels: LV.map(([title = "", description = ""], i) => ({ level: String(i), title, description, current: i === 3 })),
    answers: MQ.map(([text, on]) => ({ text, on })),
    indicative: n >= 6 ? "4 – Adaptive" : n >= 4 ? "3 – Enforced" : n >= 2 ? "2 – Defined" : n >= 1 ? "1 – Ad hoc" : "0 – Absent",
    next: ["Gate every policy change on the red-team suite in Proof.", "Review the content-gap and feedback reports monthly.", "Add new attack patterns from the vigilance team each quarter."],
  };
}

const answerMaturity: Computed = (ctx): MaturityView => {
  const b = bodyOf<MaturityAnswer>(ctx);
  const q = MQ[b.index ?? -1];
  if (!q) throw new Problem(404, "not_found", "No such statement.");
  q[1] = b.on === true;
  return maturity();
};

export const guardrailHandlers: Record<string, Computed> = {
  "guardrails.getGuardrailsOverview": getGuardrailsOverview,
  "guardrails.listChecks": listChecks,
  "guardrails.proposeCheckChange": proposeCheckChange,
  "guardrails.listPolicyChanges": listPolicyChanges,
  "guardrails.listDecisions": listDecisions,
  "guardrails.getDecision": getDecision,
  "guardrails.exportDecisions": () => ok("Decision log exported to security monitoring"),
  "guardrails.listPii": listPii,
  "guardrails.maskSample": maskSample,
  "guardrails.addPiiPattern": addPiiPattern,
  "guardrails.listTopicRails": listTopicRails,
  "guardrails.proposeTopicRail": proposeTopicRail,
  "guardrails.listAssistantPolicies": listAssistantPolicies,
  "guardrails.getAssistantPolicy": getAssistantPolicy,
  "guardrails.approveAssistantPolicy": approveAssistantPolicy,
  "guardrails.getRedteam": getRedteam,
  "guardrails.runRedteam": runRedteam,
  "guardrails.addRedteamQuestions": addRedteamQuestions,
  "guardrails.exportOwaspReport": () => ok("OWASP LLM Top 10 report card ready to download"),
  "guardrails.getMaturity": () => maturity(),
  "guardrails.answerMaturity": answerMaturity,
};
