import { http, HttpResponse } from "msw";
import { apiBase } from "config";
import { showcaseBlocks } from "data/blocks-showcase";
import { sourceById } from "data/sources";

const api = (p: string): string => `${apiBase}${p}`;

// Scripted SSE stream that follows contracts/sse/events.schema.json: every event carries
// type, seq, message_id and ts; field names are snake_case.
const encoder = new TextEncoder();

const sse = (event: string, data: Record<string, unknown>, id?: string): string => {
  const eid = id ?? typeof data.seq === "number" ? String(data.seq) : "";
  return [`id: ${eid}`, `event: ${event}`, `data: ${JSON.stringify(data)}`, "", ""].join("\n");
};

export interface ScriptStep {
  delayMs: number;
  frame: string;
}

interface SendBody {
  content?: string;
  text?: string;
  research?: boolean;
}

type Block = (typeof showcaseBlocks)[number];
const blockOf = (...types: string[]): Block[] => showcaseBlocks.filter((b) => types.includes(b.type));

const leadFor = (text: string): string => {
  const t = text.toLowerCase();
  if (/bid|compare|weigh/.test(t)) return "I compared the two bids against the RFP criteria. Bid B wins on technical score; Bid A wins on price.";
  if (/ticket|incident|servicenow|vpn|create/.test(t)) return "I have prepared the ServiceNow incident. Nothing is submitted until you approve it.";
  if (/chart|trend|slab|graph|plot/.test(t)) return "Here is the breakdown by slab, with the key figures alongside it.";
  if (/translate|bengali|hindi|sms/.test(t)) return "Here is the notice in English, Bengali and Hindi, with SMS part counts.";
  if (/leave|maternity|policy|sop|rule/.test(t)) return "Contract women employees get 26 weeks of maternity leave on full wages for the first two children.";
  return "Billing and collection both improved in November, but arrears over 180 days grew for the third month.";
};

const blocksFor = (text: string): Block[] => {
  const t = text.toLowerCase();
  if (/all blocks|showcase|every block/.test(t)) return showcaseBlocks;
  const cite = (n: number, what: string): Block => ({ type: "paragraph", text: `${what} [cite ref=${String(n)}]` });
  if (/bid|compare|weigh/.test(t)) return [...blockOf("compare", "ask"), { type: "followups", items: ["Show the scoring sheet", "Draft the award note"] }];
  if (/ticket|incident|servicenow|vpn|create/.test(t)) return [...blockOf("action"), { type: "followups", items: ["Also notify the field team", "Show known error KE-118"] }];
  if (/chart|trend|slab|graph|plot/.test(t)) return [...blockOf("kpis", "chart", "table"), { type: "source-chips", ids: ["s12", "s1"] }];
  if (/translate|bengali|hindi|sms/.test(t)) return [...blockOf("trans"), { type: "followups", items: ["Shorten for SMS", "Add a Tamil version"] }];
  if (/leave|maternity|policy|sop|rule/.test(t)) {
    const hr = sourceById("s9");
    const leaveQuote: Block = { type: "quote", text: (hr?.excerpt ?? "").replace(/[“”]/g, ""), cite: hr?.title ?? "HR Circular C-17/2025" };
    return [cite(1, "The rule comes from the HR circular"), leaveQuote, ...blockOf("kv"), { type: "source-chips", ids: ["s9", "s10"] }, { type: "followups", items: ["Who is eligible?", "Draft the application"] }];
  }
  return [
    cite(1, "The SOP requires a field visit after three consecutive zero readings"),
    ...blockOf("kpis", "table", "callout"),
    { type: "source-chips", ids: ["s1", "s2", "s8"] },
    { type: "followups", items: ["Break accuracy down by division", "Schedule this dashboard to refresh monthly"] },
  ];
};

const tokens = (text: string): string[] => text.split(/(?<=\s)/);

// Exported for the schema test.
export const buildScript = (messageId: string, body: SendBody): ScriptStep[] => {
  const text = body.content ?? body.text ?? "";
  const steps: ScriptStep[] = [];
  let seq = 0;
  const push = (event: string, data: Record<string, unknown>, delayMs: number): void => {
    seq += 1;
    steps.push({
      delayMs,
      frame: sse(event, { type: event, seq, message_id: messageId, ts: new Date().toISOString(), ...data }),
    });
  };

  push("message.started", { model_alias: "reason", assistant_id: null }, 40);
  push("thinking.delta", { summary: "Checking the SOP rule and the November figures. " }, 200);
  push("thinking.delta", { summary: "Planning which tables and charts to show." }, 150);
  if (body.research === true) {
    ["Planned lines of inquiry", "Searched SharePoint and project knowledge", "Queried connected databases", "Cross-checked figures", "Wrote the report"].forEach(
      (label, i) => {
        push("research.step", { step: i + 1, label }, 450);
      },
    );
  }
  push("tool.started", { call_id: "t1", tool: "db", label: "Queried Billing DB · monthly_reads" }, 120);
  push("tool.finished", { call_id: "t1", status: "ok" }, 450);
  push("tool.started", { call_id: "t2", tool: "search", label: "Searched project knowledge" }, 100);
  push("tool.finished", { call_id: "t2", status: "ok" }, 350);

  (/leave|maternity|policy|rule/.test(text.toLowerCase())
    ? [
        ["s9", 1],
        ["s10", 2],
      ]
    : [
        ["s2", 1],
        ["s8", 2],
      ]
  ).forEach(([sid, ref]) => {
    const src = sourceById(String(sid));
    if (!src) return;
    push(
      "citation",
      { ref, document_version_id: src.id, clause_id: `${src.id}-c1`, title: src.title, quote: src.excerpt.replace(/[“”]/g, "") },
      30,
    );
  });

  tokens(leadFor(text)).forEach((tok) => {
    push("text.delta", { text: tok }, 45);
  });

  blocksFor(text).forEach((block, idx) => {
    push("block", { block_type: block.type, block }, 120 + Math.min(idx * 10, 100));
  });

  push("message.completed", { outcome: "answered", usage: { input_tokens: 1240, output_tokens: 2180 } }, 40);
  return steps;
};

const streamResponse = (steps: ScriptStep[]): Response => {
  let cancelled = false;
  const body = new ReadableStream<Uint8Array>({
    async start(controller): Promise<void> {
      for (const step of steps) {
        await new Promise((r) => setTimeout(r, step.delayMs));
        if (cancelled) return;
        controller.enqueue(encoder.encode(step.frame));
      }
      if (!cancelled) controller.close();
    },
    cancel(): void {
      cancelled = true;
    },
  });
  return new Response(body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
    },
  });
};

const approvedRefs = new Map<string, string>();

export const streamHandlers = [
  http.post(api("/chats/:id/messages"), async ({ request }) => {
    // The POST immediately opens an SSE stream; the body is the SendMessage payload.
    const body = (await request.json().catch(() => ({}))) as SendBody;
    const messageId = `m-${Math.random().toString(36).slice(2, 10)}`;
    return streamResponse(buildScript(messageId, body));
  }),
  http.get(api("/chats/:id/stream"), () => {
    const messageId = `m-${Math.random().toString(36).slice(2, 10)}`;
    return streamResponse(buildScript(messageId, {}));
  }),
  http.post(api("/messages/:mid\\:stop"), () => new HttpResponse(null, { status: 204 })),
  http.post(api("/messages/:mid\\:retry"), () => HttpResponse.json({ ok: true })),
  http.patch(api("/messages/:mid"), () => HttpResponse.json({ ok: true })),
  http.post(api("/messages/:mid\\:feedback"), () => new HttpResponse(null, { status: 204 })),
  http.post(api("/messages/:mid/actions/:idx\\:approve"), ({ params }) => {
    const key = `${String(params.mid)}:${String(params.idx)}`;
    const ref = approvedRefs.get(key) ?? `INC00${String(10000 + Math.floor(Math.random() * 89999))}`;
    approvedRefs.set(key, ref);
    return HttpResponse.json({ ref, submittedAt: new Date().toISOString() });
  }),
  http.post(api("/messages/:mid/actions/:idx\\:cancel"), () => new HttpResponse(null, { status: 204 })),
  http.patch(api("/messages/:mid/actions/:idx"), () => HttpResponse.json({ ok: true })),
  // Health check so startup can confirm MSW is attached
  http.get(api("/healthz"), () => HttpResponse.json({ ok: true, mock: true })),
];
