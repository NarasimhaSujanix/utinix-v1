// API types — align with contracts/openapi/chat.yaml. Narrow where the SPA has stronger
// constraints than the server-side schema; widen with discriminated unions where the
// server can send one of several shapes (blocks, SSE events).

// ----- identity / workspace --------------------------------------------
export type Role = "workspace-admin" | "org-admin" | "member";

export interface UserRef {
  id: string;
  name: string;
  email?: string;
  avatarUrl?: string;
  dept?: string;
  role?: Role;
  short?: string;
  colorBg?: string;
  colorFg?: string;
}

export interface Workspace {
  id: string;
  name: string;
}

export interface Me {
  user: UserRef;
  workspaces: Workspace[];
  activeWorkspaceId?: string;
  defaults?: { modelId?: string; styleId?: string };
  usage?: Usage;
  flags?: MeFlags;
}

// From the session (I-2); contracts/openapi/chat.yaml Me.flags.
export interface MeFlags {
  groups: string[];
  roles: string[];
  app: "workspace" | "console";
  level: "pwd" | "mfa" | "phr";
  permissions: string[];
  withheld_roles: string[];
}

export interface Profile {
  nickname?: string;
  dept?: string;
  lang?: string;
  context?: string;
}
export type ProfilePatch = Partial<Profile>;

export interface Appearance {
  themePreset?: "light" | "dark" | "system";
  sidenavCollapsed?: boolean;
  fontFamily?: string;
  fontSize?: number;
  enterToSend?: boolean;
  showThinkingByDefault?: boolean;
}

export interface UsageCell {
  used: number;
  limit: number;
}
export interface Usage {
  messages?: UsageCell;
  research?: UsageCell;
  files?: UsageCell;
  topAssistantId?: string;
}
export interface LimitRequest {
  kind: "messages" | "research" | "model";
  amount: number;
  reason: string;
}

export interface Memory {
  id: string;
  text: string;
  addedAt: string;
  source?: "manual" | "inferred";
}
export interface Style {
  id: string;
  name: string;
  desc?: string;
  builtin?: boolean;
}
export interface SavedPrompt {
  id: string;
  name: string;
  body: string;
}

export interface Model {
  id: string;
  name: string;
  desc?: string;
  contextLen: number;
  enabled: boolean;
  /** An outside provider writes the answer: the question leaves the premises (ADR 0030). */
  external?: boolean;
}
export interface Suggestions {
  starters: Array<{ text: string; label?: string; icon?: string }>;
  recentProjects: ProjectSummary[];
  recentArtifacts: ArtifactSummary[];
}
export interface Banner {
  id: string;
  tone: "info" | "warn" | "err" | "success";
  text: string;
  actionHref?: string;
  actionLabel?: string;
}
export type Capabilities = Record<string, boolean>;

// ----- chats -----------------------------------------------------------
export type WhenBucket = "today" | "yesterday" | "thisWeek" | "older";
export interface ChatSummary {
  id: string;
  title: string;
  previewText?: string;
  starred?: boolean;
  projectId?: string | null;
  when: WhenBucket;
  updatedAt: string;
  idleDays?: number;
  assistantId?: string;
  archived?: { at: string; autoAt: string; auto: boolean };
}
export interface Chat extends ChatSummary {
  messages: Message[];
  artifactsReferenced?: ArtifactSummary[];
}
export interface ChatPatch {
  title?: string;
  starred?: boolean;
  projectId?: string | null;
}
export interface Page<T> {
  items: T[];
  nextCursor?: string;
}
export type ChatPage = Page<ChatSummary>;

// ----- messages --------------------------------------------------------
export type MessageRole = "user" | "assistant" | "system";
export type MessageOutcome = "answered" | "partial" | "refused" | "stopped";

export interface Message {
  id: string;
  role: MessageRole;
  createdAt: string;
  text?: string;
  files?: FileRef[];
  research?: boolean;
  assistantId?: string;
  modelId?: string;
  styleId?: string;
  blocks?: Block[];
  followups?: string[];
  feedback?: "up" | "down";
  outcome?: MessageOutcome;
  refusalType?: "not_found" | "not_permitted" | "out_of_scope";
  usage?: { inputTokens?: number; outputTokens?: number };
  thinkingSummary?: string;
  /** Seconds the model spent thinking, shown as "Thought for 9s". */
  thinkingSecs?: number;
  /** Name of the response style applied (e.g. "Formal circular"). */
  styleName?: string;
  /** Citation ref -> source id for this message's `[cite ref=N]` tokens. */
  citations?: Record<number, string>;
  toolCalls?: ToolCall[];
  research_?: ResearchState;
  streaming?: boolean;
}

export interface ToolCall {
  callId: string;
  tool: string;
  label: string;
  /** Short result, e.g. "3 queries". */
  detail?: string;
  status?: "ok" | "denied" | "failed";
}

export interface ResearchState {
  steps: Array<{ step: string; label: string }>;
  sourcesSeen?: number;
  kept?: number;
  minutes?: number;
  done?: boolean;
}

export interface SendMessageBody {
  text: string;
  files?: FileRef[];
  research?: boolean;
  assistantId?: string;
  modelId: string;
  styleId?: string;
  connectors?: string[];
  showThinking?: boolean;
}

export interface Feedback {
  thumb: "up" | "down";
  reasons?: string[];
  note?: string;
}

export interface ActionApproval {
  fieldOverrides?: Record<string, string>;
  secondApproverId?: string;
}
export interface ActionResult {
  ref: string;
  submittedAt: string;
}

// ----- blocks (discriminated by block_type; keep shape minimal for scaffold) ----
export interface BaseBlock {
  type: string;
  blockId?: string;
}
export interface ParagraphBlock extends BaseBlock {
  type: "paragraph";
  text: string; // may contain `[cite ref=N]` tokens — parsed by the renderer
}
export interface ListBlock extends BaseBlock {
  type: "list";
  ordered?: boolean;
  items: string[];
}
export interface HeadingBlock extends BaseBlock {
  type: "heading";
  text: string;
  level: 2 | 3;
}
export interface TableBlock extends BaseBlock {
  type: "table";
  head: string[];
  rows: string[][];
  foot?: string[];
}
export interface CodeBlock extends BaseBlock {
  type: "code";
  lang: string;
  code?: string;
  artifactId?: string;
}
export interface CalloutBlock extends BaseBlock {
  type: "callout";
  tone: "info" | "warn" | "success";
  text: string;
}
export interface DraftBlock extends BaseBlock {
  type: "draft";
  title: string;
  body: string;
}
export interface ArtRefBlock extends BaseBlock {
  type: "art";
  artifactId: string;
}
export interface SourceChipsBlock extends BaseBlock {
  type: "source-chips";
  ids: string[];
}
export interface ActionBlock extends BaseBlock {
  type: "action";
  system: string;
  title: string;
  fields: Array<[string, string]>;
  state: "pending" | "busy" | "done" | "cancelled";
  ref?: string;
}
export interface ChartSeries {
  name: string;
  values: number[];
  color?: string;
  dash?: boolean;
}
export interface ChartBlock extends BaseBlock {
  type: "chart";
  kind: "bar" | "line" | "donut" | "hbar";
  title: string;
  sub?: string;
  unit?: string;
  labels?: string[];
  series?: ChartSeries[];
  items?: Array<[string, number, string?]>;
  target?: number;
  targetLabel?: string;
}
export interface KpisBlock extends BaseBlock {
  type: "kpis";
  items: Array<{
    label: string;
    value: string;
    delta?: string;
    direction?: "up" | "down";
  }>;
}
export interface FileBlock extends BaseBlock {
  type: "file";
  name: string;
  kind: string;
  detail: string;
  csv?: string;
}
export interface CheckBlock extends BaseBlock {
  type: "check";
  items: Array<{ label: string; checked: boolean }>;
}
export interface QuoteBlock extends BaseBlock {
  type: "quote";
  text: string;
  cite: string;
}
export interface CompareBlock extends BaseBlock {
  type: "compare";
  items: Array<{
    title: string;
    sub?: string;
    winner?: boolean;
    pros: string[];
    cons: string[];
  }>;
}
export interface TimelineBlock extends BaseBlock {
  type: "timeline";
  items: Array<{
    when: string;
    title: string;
    detail?: string;
    state: "done" | "now" | "next";
  }>;
}
export interface AskBlock extends BaseBlock {
  type: "ask";
  question: string;
  options: Array<{ text: string; hint?: string }>;
}
export interface KvBlock extends BaseBlock {
  type: "kv";
  items: Array<[string, string]>;
}
export interface TransBlock extends BaseBlock {
  type: "trans";
  items: Array<{ lang: string; text: string; bcp47: string; smsParts: number }>;
}
export interface EmailBlock extends BaseBlock {
  type: "email";
  to: string;
  cc?: string;
  subject: string;
  body: string;
}
export interface DiffBlock extends BaseBlock {
  type: "diff";
  before: string;
  after: string;
}
export interface MathBlock extends BaseBlock {
  type: "math";
  latex: string;
  where?: string;
}
export interface DetailsBlock extends BaseBlock {
  type: "details";
  summary: string;
  blocks: Block[];
}
export interface RunBlock extends BaseBlock {
  type: "run";
  script: string;
  lang: string;
  stdout?: string;
}
export interface NoticeBlock extends BaseBlock {
  type: "notice";
  kind: "guard" | "error" | "memory" | "notfound" | "info";
  text: string;
}
export interface PhotoBlock extends BaseBlock {
  type: "photo";
  url?: string;
  caption: string;
}
export interface FlowBlock extends BaseBlock {
  type: "flow";
  items: Array<{ label: string; kind?: "decision" | "end" }>;
  note?: string;
}
export interface AgentPlanBlock extends BaseBlock {
  type: "agentplan";
  name: string;
  trigger: string;
  level: 1 | 2 | 3 | 4;
  goal: string;
  steps: Array<[string, "read" | "check" | "write" | "think"]>;
}
export interface FollowupsBlock extends BaseBlock {
  type: "followups";
  items: string[];
}
export interface UnknownBlock extends BaseBlock {
  type: string;
  payload?: unknown;
}

export type Block =
  | ParagraphBlock
  | ListBlock
  | HeadingBlock
  | TableBlock
  | CodeBlock
  | CalloutBlock
  | DraftBlock
  | ArtRefBlock
  | SourceChipsBlock
  | ActionBlock
  | ChartBlock
  | KpisBlock
  | FileBlock
  | CheckBlock
  | QuoteBlock
  | CompareBlock
  | TimelineBlock
  | AskBlock
  | KvBlock
  | TransBlock
  | EmailBlock
  | DiffBlock
  | MathBlock
  | DetailsBlock
  | RunBlock
  | NoticeBlock
  | PhotoBlock
  | FlowBlock
  | AgentPlanBlock
  | FollowupsBlock
  | UnknownBlock;

// ----- SSE events ------------------------------------------------------
export type SseEventType =
  | "message.started"
  | "message.completed"
  | "message.stopped"
  | "error"
  | "thinking.delta"
  | "text.delta"
  | "block"
  | "citation"
  | "tool.started"
  | "tool.finished"
  | "research.step"
  | "heartbeat";

export interface SseBaseEnvelope {
  type: SseEventType;
  seq: number;
  message_id: string;
  ts: string;
}
export interface SseMessageStarted extends SseBaseEnvelope {
  type: "message.started";
  model_alias: string;
  assistant_id?: string;
}
export interface SseMessageCompleted extends SseBaseEnvelope {
  type: "message.completed";
  outcome: MessageOutcome;
  refusal_type?: string;
  usage?: { input_tokens: number; output_tokens: number };
}
export interface SseMessageStopped extends SseBaseEnvelope {
  type: "message.stopped";
  reason: "user" | "timeout" | "kill_switch";
}
export interface SseErrorEvent extends SseBaseEnvelope {
  type: "error";
  code: string;
  retry_after_s?: number;
}
export interface SseThinkingDelta extends SseBaseEnvelope {
  type: "thinking.delta";
  summary: string;
}
export interface SseTextDelta extends SseBaseEnvelope {
  type: "text.delta";
  text: string;
}
export interface SseBlock extends SseBaseEnvelope {
  type: "block";
  block_type: string;
  block: Block;
}
export interface SseCitation extends SseBaseEnvelope {
  type: "citation";
  ref: number;
  document_version_id: string;
  clause_id: string;
  title: string;
  page?: number;
  quote: string;
}
export interface SseToolStarted extends SseBaseEnvelope {
  type: "tool.started";
  call_id: string;
  tool: string;
  label: string;
}
export interface SseToolFinished extends SseBaseEnvelope {
  type: "tool.finished";
  call_id: string;
  status: "ok" | "denied" | "failed";
}
export interface SseResearchStep extends SseBaseEnvelope {
  type: "research.step";
  step: string;
  label: string;
}
export interface SseHeartbeat extends SseBaseEnvelope {
  type: "heartbeat";
}

export type SseEvent =
  | SseMessageStarted
  | SseMessageCompleted
  | SseMessageStopped
  | SseErrorEvent
  | SseThinkingDelta
  | SseTextDelta
  | SseBlock
  | SseCitation
  | SseToolStarted
  | SseToolFinished
  | SseResearchStep
  | SseHeartbeat;

// ----- projects --------------------------------------------------------
export type ProjectColor = "pri" | "sec" | "ok" | "warn" | "err";
export interface ProjectSummary {
  id: string;
  name: string;
  color: ProjectColor;
  desc?: string;
  updatedAt: string;
  members?: UserRef[];
  starred?: boolean;
  chats?: number;
  filesCount?: number;
}
export interface Project extends ProjectSummary {
  instr?: string;
  capacity?: { usedPct: number };
  defaults?: { modelId?: string; styleId?: string };
  allowMemberPublish?: boolean;
  files?: ProjectFile[];
}
export interface ProjectCreate {
  name: string;
  desc?: string;
  visibility?: "invited" | "workspace";
}
export type ProjectPatch = Partial<
  Pick<Project, "name" | "desc" | "instr"> & {
    defaultModelId?: string;
    allowPublish?: boolean;
  }
>;
export interface ProjectFile {
  id: string;
  name: string;
  type: "PDF" | "XLS" | "CSV" | "DOC" | "SP" | "SQL" | "IMG" | "TXT";
  size: string;
  addedBy: string;
  addedAt: string;
}
export interface ProjectMember {
  user: UserRef;
  role: "owner" | "editor" | "chatter";
}
export interface ProjectMemberInvite {
  ids?: string[];
  groupId?: string;
  role: "owner" | "editor" | "chatter";
}
export interface Activity {
  at: string;
  actor: UserRef;
  text: string;
}
export type ProjectPage = Page<ProjectSummary>;

// ----- artifacts -------------------------------------------------------
export type ArtifactType =
  | "Document"
  | "Dashboard"
  | "Code"
  | "Diagram"
  | "App"
  | "Report";
export interface ArtifactSummary {
  id: string;
  type: ArtifactType;
  title: string;
  updatedAt?: string;
  by?: UserRef;
  projectId?: string | null;
}
export interface Artifact extends ArtifactSummary {
  chatId?: string;
  visibility?: string;
  versions?: number;
  interactive?: boolean;
  lang?: string;
  html?: string;
  code?: string;
}
export interface ArtifactVersion {
  version: number;
  at: string;
  by?: UserRef;
  note?: string;
}
export interface PublishRequest {
  scope: "private" | "workspace" | "org";
  allowRemix?: boolean;
}
export interface Comment {
  id: string;
  by: UserRef;
  at: string;
  body: string;
}
export type ArtifactPage = Page<ArtifactSummary>;

// ----- assistants ------------------------------------------------------
export type AssistantStatus = "live" | "pilot" | "private" | "pendingApproval";
export interface Assistant {
  id: string;
  name: string;
  dept?: string;
  icon?: string;
  desc?: string;
  starters?: string[];
  knowledgeSummary?: string;
  toolsSummary?: string;
  uses?: number;
  pilot?: boolean;
  staff?: UserRef;
  owner?: UserRef;
  status?: AssistantStatus;
  ver?: number;
  editors?: UserRef[];
  groups?: string[];
  welcome?: string;
  instr?: string;
  length?: string;
  lang?: string[];
  stats?: {
    questions?: number;
    helpful?: number;
    unanswered?: number;
    score?: number;
  };
}
export interface AssistantCreate {
  name: string;
  desc?: string;
  instr?: string;
  starters?: string[];
  length?: string;
  lang?: string[];
  collections?: string[];
  tools?: string[];
  publishScope?: "me" | "request";
}
export interface AssistantTest {
  id: string;
  question: string;
  goodAnswer: string;
  lastResult?: "pass" | "fail" | "running";
}
export interface AssistantTestResult {
  id: string;
  result: "pass" | "fail";
}
export interface AssistantQA {
  id?: string;
  q: string;
  a: string;
  by?: UserRef;
  draft?: boolean;
}
export interface AssistantDoc {
  id: string;
  name: string;
  type?: string;
  size?: string;
  pages?: number;
  status?: "live" | "superseded" | "draft" | "held" | "processing";
}
export interface AssistantVersion {
  ver: number;
  at: string;
  by?: UserRef;
  summary?: string;
  status?: string;
}
export interface PublishResult {
  releaseGate?: {
    passPct?: number;
    testsTotal?: number;
    testsPassed?: number;
    leaks?: number;
  };
  liveVersion?: number;
  pendingAdminItems?: unknown[];
}
export type AssistantPage = Page<Assistant>;

// ----- agents ----------------------------------------------------------
export type AgentLevel = 1 | 2 | 3 | 4;
export type AgentStatus = "active" | "draft" | "paused";
export interface Step {
  title: string;
  kind: "read" | "check" | "write" | "think";
  tool?: string;
  out?: string;
  detail?: string;
  state?: "done" | "running" | "waiting" | "skipped" | "todo";
}
export interface Agent {
  id: string;
  name: string;
  dept?: string;
  level: AgentLevel;
  trigger?: string;
  on?: boolean;
  owner?: UserRef;
  status?: AgentStatus;
  desc?: string;
  tools?: Array<{ system: string; action: string; permitted: string }>;
  limits?: {
    maxSteps?: number;
    maxMinutes?: number;
    maxCostINR?: number;
    maxRecords?: number;
  };
  plan?: Step[];
  runs?: number;
  ok?: number;
  costSavedINR?: string;
}
export interface AgentCreate {
  name: string;
  dept?: string;
  level: AgentLevel;
  trigger?: string;
  desc?: string;
  tools?: unknown[];
  limits?: Agent["limits"];
  plan?: Step[];
  source?: "template" | "draft";
  goalFreeText?: string;
}
export interface Run {
  id: string;
  agentId: string;
  startedAt: string;
  startedBy?: UserRef;
  status:
    | "running"
    | "waitingForYou"
    | "completed"
    | "stopped"
    | "failed";
  steps: Step[];
  used?: { steps?: number; minutes?: number; costINR?: number };
  outputs?: Array<{ filename: string; type?: string; detail?: string }>;
  test?: boolean;
  note?: string;
}
export type AgentPage = Page<Agent>;

// ----- scheduled -------------------------------------------------------
export interface ScheduledTask {
  id: string;
  name: string;
  sched?: string;
  projectId?: string;
  on?: boolean;
  nextAt?: string;
  lastStatus?: "ok" | "err";
  lastAt?: string;
  prompt?: string;
  notify?: string[];
}
export interface ScheduledCreate {
  name: string;
  prompt: string;
  sched: { repeat: string; time: string; tz?: string };
  projectId?: string;
  notify?: string[];
  modelId?: string;
}

// ----- connectors ------------------------------------------------------
export type ConnectorStatus = "connected" | "expired" | "available";
export type ConnectorCategory =
  | "data"
  | "documents"
  | "communication"
  | "work-tracking"
  | "custom-mcp";
export type ToolPolicy = "always" | "ask" | "blocked" | "blockedByAdmin";
export interface Connector {
  id: string;
  name: string;
  shortName?: string;
  category: ConnectorCategory;
  status: ConnectorStatus;
  tone?: string;
  desc?: string;
  custom?: boolean;
  tools: Array<{ tool: string; desc?: string; policy: ToolPolicy }>;
}
export interface CustomConnectorCreate {
  name: string;
  mcpUrl: string;
  auth?: "sso" | "none";
  audience?: string;
}

// ----- knowledge -------------------------------------------------------
export interface KnowledgeCollection {
  id: string;
  name: string;
  dept?: string;
  owner?: UserRef;
  editors?: UserRef[];
  sensitivity?: "internal" | "restricted";
  noAccess?: boolean;
  count?: number;
  /** The newest published version's time, else the collection's creation (ISO). */
  updatedAt?: string;
  quality?: number[];
  docs?: KnowledgeDoc[];
  review?: KnowledgeDoc[];
}
export interface KnowledgeDoc {
  id: string;
  name: string;
  type?: string;
  by?: UserRef;
  effectiveAt?: string;
  /** When the version in force was published (ISO). */
  updatedAt?: string;
  status: "live" | "superseded" | "review" | "held" | "rejected" | "processing";
  /** Read Quality: percent of the version in force read with nothing in doubt. */
  quality?: number;
  /** Places the reader was not sure of that no knowledge owner has accepted yet. */
  toCheck?: number;
  pages?: number;
  stage?: string;
  reason?: string;
  /** A file waiting for review: its name is in force, being read or waiting too. */
  replaces?: boolean;
}
export interface KnowledgeSearchHit {
  snippet: string;
  docId: string;
  page?: number;
  score?: number;
}

// ----- tasks / workflows ----------------------------------------------
export type TaskKind = "approval" | "input";
export type TaskStatus = "todo" | "done";
export interface WorkflowTask {
  id: string;
  kind: TaskKind;
  title: string;
  workflowId?: string;
  runId?: string;
  dueAt?: string;
  dueSoon?: boolean;
  fromUserId?: string;
  role?: string;
  summary?: string;
  status: TaskStatus;
  doneAt?: string;
  facts?: Array<[string, string]>;
  checks?: Array<[string, string]>;
  sampleText?: string;
  choices?: string[];
  steps?: Array<{ name: string; type: string; state: "done" | "current" | "todo" }>;
}
export interface TaskDecision {
  decision: "approve" | "reject" | "sendBack" | "submit";
  comment?: string;
  choice?: string;
  secondApproverId?: string;
}
export interface WorkflowForm {
  i: number;
  title: string;
  workflowId?: string;
  desc?: string;
  fields: Array<[string, string | string[]]>;
  nextSteps?: string[];
}

// ----- sources / notifications / search ------------------------------
export interface Source {
  id: string;
  title: string;
  kind:
    | "db-table"
    | "pdf-project"
    | "pdf-attached"
    | "sharepoint-doc"
    | "knowledge-article";
  /** Human label for the kind when it is not one of the enum values (e.g. "PDF in collection"). */
  kindLabel?: string;
  via: string;
  excerpt: string;
  accessOk: boolean;
  retrievedAt: string;
  deepLinkUrl?: string;
}
export interface Notification {
  id: string;
  at: string;
  title: string;
  text?: string;
  read?: boolean;
  href?: string;
}
export interface SearchHit {
  id: string;
  type:
    | "chat"
    | "project"
    | "artifact"
    | "connector"
    | "assistant"
    | "agent"
    | "knowledge";
  title: string;
  snippet?: string;
  href?: string;
}
export interface FileRef {
  fileId: string;
  name: string;
  size: number;
  kind: string;
  url?: string;
  pii?: { held: boolean; reason?: string };
}
export interface JobRef {
  jobId: string;
}
export interface ShareRequest {
  scope?: "invited" | "workspace" | "org";
  invitees?: UserRef[];
  permission?: "view" | "comment" | "edit";
}
export interface ShareResult {
  url: string;
  shareId: string;
}

// ----- API error -------------------------------------------------------
export interface ApiError extends Error {
  status: number;
  code: string;
  title?: string | undefined;
  detail?: string | undefined;
}
