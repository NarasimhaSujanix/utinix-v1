import type { Block, Message } from "components/blocks/types";
import { showcaseBlocks } from "data/blocks-showcase";
import { chatStore } from "data/chats";
import { refConversations } from "data/refConversations";

export interface ChatPayload {
  id: string;
  title: string;
  when: string;
  updatedAt: string;
  messages: Message[];
  /** Citation ref number -> source id, for [cite ref=N] tokens in paragraphs. */
  citations: Record<number, string>;
}

export const defaultCitations: Record<number, string> = { 1: "s2", 2: "s8", 3: "s9", 4: "s12" };

const pick = (...types: Block["type"][]): Block[] =>
  types.flatMap((t) => showcaseBlocks.filter((b) => b.type === t));

const user = (id: string, text: string): Message => ({
  id,
  role: "user",
  createdAt: new Date(Date.now() - 3_600_000).toISOString(),
  text,
});

const assistant = (id: string, blocks: Block[], extra: Partial<Message> = {}): Message => ({
  id,
  role: "assistant",
  createdAt: new Date(Date.now() - 3_500_000).toISOString(),
  modelId: "reason",
  outcome: "answered",
  toolCalls: [
    { callId: `${id}-t1`, tool: "db", label: "Queried Billing DB · billing schema", status: "ok" },
    { callId: `${id}-t2`, tool: "search", label: "Searched project knowledge", status: "ok" },
  ],
  thinkingSummary: "Check the SOP rule for repeated zero readings, then pull the November numbers.",
  blocks,
  ...extra,
});

/** One message with every one of the 29 block types, for visual QA and demos. */
const showcaseChat: ChatPayload = {
  id: "c_blocks",
  title: "All block types (showcase)",
  when: "today",
  updatedAt: new Date().toISOString(),
  citations: defaultCitations,
  messages: [
    user("c_blocks-u1", "Show me every kind of answer block you can produce."),
    assistant("c_blocks-a1", showcaseBlocks),
  ],
};

const feederChat: ChatPayload = {
  id: "c_feeder",
  title: "Urban feeder complaints — Ward 12",
  when: "today",
  updatedAt: new Date().toISOString(),
  citations: defaultCitations,
  messages: [
    user("c_feeder-u1", "How did billing and collection do in November, and where should I look first?"),
    assistant("c_feeder-a1", [
      ...pick("notice", "paragraph", "kpis", "chart", "table", "callout"),
      { type: "source-chips", ids: ["s1", "s2"] },
      ...pick("followups"),
    ]),
  ],
};

const sampleBy: Record<string, () => ChatPayload> = {
  c_feeder: () => feederChat,
  c_blocks: () => showcaseChat,
  c_tariff: () => ({
    ...feederChat,
    id: "c_tariff",
    title: "Tariff revision circular draft",
    messages: [
      user("c_tariff-u1", "Draft the tariff revision circular in formal style and tighten the daily-report instruction."),
      assistant("c_tariff-a1", [
        { type: "paragraph", text: "Here is the circular in the formal register. I also rewrote the daily-report instruction." },
        ...pick("draft", "diff", "email", "code", "art"),
        ...pick("followups"),
      ]),
    ],
  }),
  c_pilot: () => ({
    ...feederChat,
    id: "c_pilot",
    title: "Research: smart-meter pilot learnings",
    messages: [
      user("c_pilot-u1", "Research the smart-meter pilot learnings from our internal sources."),
      assistant(
        "c_pilot-a1",
        [
          { type: "paragraph", text: "Report built from 23 internal sources. The pilot cut billing disputes but raised installation rework." },
          ...pick("compare", "timeline", "flow", "agentplan"),
          { type: "source-chips", ids: ["s5", "s6", "s7"] },
        ],
        {
          research_: {
            steps: [
              { step: "1", label: "Planned lines of inquiry" },
              { step: "2", label: "Searched SharePoint and project knowledge" },
              { step: "3", label: "Queried connected databases" },
              { step: "4", label: "Cross-checked figures" },
              { step: "5", label: "Wrote the report" },
            ],
            sourcesSeen: 23,
            kept: 14,
            minutes: 3,
            done: true,
          },
        },
      ),
    ],
  }),
  c_bengali: () => ({
    ...feederChat,
    id: "c_bengali",
    title: "Translate notice to Bengali",
    messages: [
      user("c_bengali-u1", "Translate the shutdown notice to Bengali and Hindi."),
      assistant("c_bengali-a1", [...pick("trans", "kv", "check", "math", "details", "photo", "file", "run", "ask")]),
    ],
  }),
};

const titleFor = (id: string): string | undefined => {
  const found = [...chatStore.active, ...chatStore.archived].find((c) => c.id === id);
  return found?.title;
};

const previewFor = (id: string): string => {
  const found = chatStore.active.find((c) => c.id === id);
  return found?.previewText ?? "The working files for this are in the project. Ask a follow-up to go further.";
};

/** Chats created at runtime through POST /chats (kept for the lifetime of the mock worker). */
export const createdChats = new Map<string, { title: string }>();

/** Reference conversations: stamp message times so they read as recent. */
const refPayload = (id: string, messages: Message[]): ChatPayload => {
  const base = Date.now() - messages.length * 90_000;
  const stamped = messages.map((m, i) => ({ ...m, createdAt: new Date(base + i * 60_000).toISOString() }));
  const citations: Record<number, string> = {};
  stamped.forEach((m) => {
    Object.assign(citations, m.citations);
  });
  return {
    id,
    title: titleFor(id) ?? `Chat ${id}`,
    when: "today",
    updatedAt: new Date().toISOString(),
    messages: stamped,
    citations,
  };
};

export const getChatPayload = (id: string): ChatPayload => {
  const factory = sampleBy[id];
  if (factory) return factory();
  const ref = refConversations[id];
  if (ref) return refPayload(id, ref);
  const title = createdChats.get(id)?.title ?? titleFor(id) ?? `Chat ${id}`;
  const isNew = createdChats.has(id);
  const messages: Message[] = isNew
    ? []
    : [
        user(`${id}-u1`, `Help me with: ${title.toLowerCase()}`),
        assistant(
          `${id}-a1`,
          [
            { type: "paragraph", text: `${previewFor(id).replace(/\.$/, "")}. See [cite ref=1] for the rule I used.` },
            { type: "paragraph", text: "The working files for this are in the project. Ask a follow-up to go further." },
            { type: "followups", items: ["Summarise this in three bullets", "Make it a document"] },
          ],
          { toolCalls: [{ callId: `${id}-t1`, tool: "search", label: "Searched project knowledge", status: "ok" }] },
        ),
      ];
  return {
    id,
    title,
    when: "today",
    updatedAt: new Date().toISOString(),
    messages,
    citations: defaultCitations,
  };
};
