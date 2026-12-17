// The console API contract. `cli/console.py` implements it; every page reads it through
// `src/api/hooks.ts`. Change this file first, then both sides.
//
// Rules for every route: JSON only; 127.0.0.1 only; POST needs `Content-Type: application/json`;
// nothing in a response may contain user text, names, phone numbers or document text (I-1).

// ───────────────────────────────────────────────────────────── layers

/** The 12 layers of docs/GUIDE.md, in the order a question travels through them. */
export type LayerId =
  | "converse-chat"
  | "converse-admin"
  | "keystone"
  | "shield-proof"
  | "weave"
  | "lens"
  | "vault"
  | "conduit"
  | "cortex-forge"
  | "relay"
  | "pulse"
  | "bedrock";

/** How much of the layer exists in the repo. */
export type BuildState = "built" | "partial" | "stub";

/** What is running right now.
 * - up: every required service answers
 * - degraded: some required service is down or paused
 * - down: no required service answers
 * - library: built code with no process of its own (it runs inside the API)
 * - not_built: nothing to run yet */
export type RunState = "up" | "degraded" | "down" | "library" | "not_built";

export interface Commit {
  sha: string; // 7 characters
  date: string; // ISO 8601
  author: string;
  subject: string;
}

export interface CodeStats {
  paths: string[]; // repo-relative folders this layer owns (docs/GUIDE.md)
  files: number;
  lines: number;
  tests: number; // test functions that target this layer
  has_ports: boolean;
  has_fakes: boolean;
}

export interface LayerSummary {
  id: LayerId;
  name: string; // "Cortex + Forge"
  owners: string[]; // people, from docs/GUIDE.md: ["Lourdu Raju"]
  team: string; // CODEOWNERS team: "@SujanixPvtLtd/cortex-forge"
  purpose: string; // one sentence: what the layer does
  build: BuildState;
  run: RunState;
  services: string[]; // Service.id values that belong to this layer
  up: number; // required services answering
  required: number; // required services
  code: CodeStats;
  invariants: string[]; // ["I-4", "I-5"]
  last_commit: Commit | null;
}

export interface PortMethod {
  name: string;
  signature: string; // "async def retrieve(self, scope: RetrievalScope, ...) -> list[Chunk]"
  doc: string; // first docstring paragraph, "" if none
}

/** A Protocol in the layer's ports.py: the layer's public functions. */
export interface PortSpec {
  name: string;
  doc: string;
  methods: PortMethod[];
  has_fake: boolean; // a class in fakes.py implements it
}

export interface DocRef {
  path: string; // repo-relative, readable through GET /api/v2/doc
  title: string;
  kind: "readme" | "adr" | "runbook" | "playbook" | "contract" | "guide" | "plan";
  status?: string; // ADR status line, e.g. "Accepted"
}

export interface Invariant {
  id: string; // "I-5"
  text: string;
}

export interface FileStat {
  path: string;
  lines: number;
}

export interface LayerDetail extends LayerSummary {
  readme: string; // markdown of the layer's README.md, "" if none
  ports: PortSpec[];
  docs: DocRef[];
  invariant_texts: Invariant[];
  files: FileStat[]; // largest first, at most 40
  commits: Commit[]; // newest first, at most 12
  contracts: string[]; // repo-relative contract files the layer owns or reviews
  reviewers_for: string[]; // "You are a required reviewer for" column of docs/GUIDE.md
  env: string[]; // environment variable NAMES the layer reads (never values)
}

// ───────────────────────────────────────────────────────────── services

export type ServiceKind = "model" | "process" | "container" | "compose";
export type ServiceState = "up" | "down" | "paused" | "starting" | "stopping";
export type ServiceAction = "start" | "stop" | "restart" | "pause" | "resume";

/** One thing that listens on a port or runs in the background. */
export interface Service {
  id: string; // "forge.reason", "vault.dev-db", "weave.api", "pulse.grafana", "bedrock.synth-live"
  layer: LayerId;
  name: string; // "reason (gemma, 26 GiB)"
  what: string; // one line: what it does
  kind: ServiceKind;
  owner: string;
  port: number | null;
  url: string | null; // a link worth opening, if any
  state: ServiceState;
  required: boolean; // counts towards the layer's run state
  latency_ms: number | null; // health probe time when up
  pid: number | null;
  memory_gib: number | null; // resident memory when known
  since: string | null; // ISO 8601 start time when known
  actions: ServiceAction[]; // what the console may do to it right now
  start_command: string; // the `utinix ...` command that starts it, for display
  log: string | null; // name for GET /api/v2/logs/{name}, if it has a log
}

// ───────────────────────────────────────────────────────────── overview

export interface HostInfo {
  name: string;
  lan_ip: string;
  now: string; // ISO 8601, IST
  memory: { total_gib: number; available_gib: number; floor_gib: number };
  gpu: { name: string; used_gib: number; total_gib: number; utilisation_pct: number } | null;
  load: [number, number, number];
  disk: { free_gib: number; total_gib: number };
}

export interface GitInfo {
  branch: string;
  head: Commit;
  dirty: number; // changed files in the working tree
  ahead: number; // commits not on origin/main
}

/** GET /api/v2/overview. Polled every 5 s; must answer in under 1 s. */
export interface Overview {
  host: HostInfo;
  git: GitInfo;
  layers: LayerSummary[];
  services: Service[];
}

// ───────────────────────────────────────────────────────────── jobs (CLI control)

/** One `cli/utinix` command the console may run. GET /api/v2/commands lists them. */
export interface CommandSpec {
  id: string; // "models.restart"
  args: string[]; // ["models", "restart"]
  title: string; // "Restart the models"
  group: string; // "Everything" | "Models" | "Pulse" | "API" | "Chat" | "Synthetic data" | "Checks"
  mutating: boolean; // changes what is running or stored: the UI asks to confirm
  slow: boolean; // usually takes more than 10 s
  takes: string | null; // free argument hint, e.g. "NAME" or "TEXT"; null if none
}

/** POST /api/v2/run with body RunRequest answers with newline-delimited JSON, one JobEvent a line.
 * Only `cli/utinix` is ever run, with `args` passed as an argument list (no shell). */
export interface RunRequest {
  args: string[];
}

export type JobEvent =
  | { t: "start"; job: string; args: string[]; at: string }
  | { t: "out"; data: string } // raw output, may contain ANSI colour codes
  | { t: "exit"; code: number; ms: number };

export interface Job {
  id: string;
  args: string[];
  started: string;
  ended: string | null;
  code: number | null; // null while running
  ms: number | null;
}

/** GET /api/v2/jobs: newest first, at most 50. GET /api/v2/jobs/{id} adds the output. */
export interface JobDetail extends Job {
  output: string;
}

// POST /api/v2/jobs/{id}/cancel -> { ok: boolean }
// POST /api/v2/services/{id}/{action} -> the same JobEvent stream as /api/v2/run.

// ───────────────────────────────────────────────────────────── logs

/** GET /api/v2/logs: which logs exist. GET /api/v2/logs/{name}?lines=300 returns LogTail.
 * GET /api/v2/logs/{name}/follow streams {"line": "..."} objects, newline-delimited. */
export interface LogInfo {
  name: string;
  service: string | null; // Service.id
  bytes: number;
  modified: string | null;
}

export interface LogTail {
  name: string;
  lines: string[];
}

// ───────────────────────────────────────────────────────────── specs

/** GET /api/v2/specs */
export interface Specs {
  invariants: Invariant[];
  adrs: DocRef[];
  docs: DocRef[]; // guide, runbooks, playbooks, layer READMEs
  contracts: { path: string; kind: "openapi" | "sse" | "blocks" | "policy"; operations: number }[];
  plans: { path: string; title: string }[]; // PDFs: listed, not rendered
  walls: { name: string; kept: boolean | null }[]; // import-linter contracts; null: not run yet
}

/** GET /api/v2/doc?path=docs/adr/0003-...md. Only markdown and YAML inside the repo's docs/,
 * contracts/, layer READMEs and AGENTS.md files. */
export interface Doc {
  path: string;
  title: string;
  text: string;
  format: "markdown" | "yaml";
}

// ───────────────────────────────────────────────────────────── data

export interface SourceDatabase {
  name: "hrms" | "billing" | "trueread";
  up: boolean;
  loaded_until: string | null;
  size_mb: number | null;
  tables: { name: string; rows: number }[]; // row estimates, largest first
  views: number; // masked views in the api schema
}

/** GET /api/v2/data: counts only, never row contents. */
export interface DataOverview {
  sources: SourceDatabase[];
  live: { running: boolean; last_tick: string | null; ticks: number };
  identity: { users: number; active: number; groups: number; memberships: number } | null;
  knowledge: { documents: number; versions_in_force: number; chunks_in_force: number } | null;
  requests: { last_hour: number; last_day: number } | null; // Conduit's request log
  answer_keys: { present: boolean; cases: string[]; modified: string | null };
}

// ───────────────────────────────────────────────────────────── existing routes (cli/console.py)

// GET /api/models, /api/aliases and /api/status, and POST /api/models, /api/ask, /api/trace and
// /api/selftest keep the shapes they had before the redesign. Their types live with the pages
// that use them: src/features/models/api.ts and src/features/trace/types.ts.
