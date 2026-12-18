import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { buildScript } from "./stream";

// The mock stream must emit exactly what contracts/sse/events.schema.json defines (#154):
// only the 12 event types, each with the envelope and its required fields, and no unknown fields.
interface Def { required?: string[]; properties?: Record<string, unknown> }
const schemaPath = fileURLToPath(new URL("../../../../../contracts/sse/events.schema.json", import.meta.url));
const schema = JSON.parse(readFileSync(schemaPath, "utf-8")) as { $defs: Record<string, Def> };
const EVENT_TYPES = ["message.started", "message.completed", "message.stopped", "error", "thinking.delta", "text.delta", "block", "citation", "tool.started", "tool.finished", "research.step", "heartbeat"];

const parse = (frame: string): { event: string; data: Record<string, unknown> } => {
  const lines = frame.split("\n");
  const event = lines.find((l) => l.startsWith("event: "))?.slice(7) ?? "";
  const data = lines.find((l) => l.startsWith("data: "))?.slice(6) ?? "{}";
  return { event, data: JSON.parse(data) as Record<string, unknown> };
};

const PROMPTS = ["What is the leave policy?", "Show the trend chart by slab", "Compare the two bids", "Create a ServiceNow ticket", "Translate the notice to Bengali", "Arrears ageing by division"];

describe("mock chat stream vs events.schema.json", () => {
  it("defines the 12 event types the test expects", () => {
    for (const t of EVENT_TYPES) expect(schema.$defs[t], t).toBeDefined();
  });

  for (const research of [false, true]) {
    for (const prompt of PROMPTS) {
      it(`conforms for "${prompt}"${research ? " (research)" : ""}`, () => {
        const frames = buildScript("m-1", { content: prompt, research }).map((s) => parse(s.frame));
        expect(frames.length).toBeGreaterThan(2);
        let lastSeq = -1;
        for (const { event, data } of frames) {
          expect(EVENT_TYPES, `unknown event ${event}`).toContain(event);
          expect(data.type).toBe(event);
          for (const k of ["type", "seq", "message_id", "ts"]) expect(data, `${event} needs ${k}`).toHaveProperty(k);
          const def = schema.$defs[event];
          for (const k of def?.required ?? []) expect(data, `${event} needs ${k}`).toHaveProperty(k);
          const known = new Set(["seq", "message_id", "ts", ...Object.keys(def?.properties ?? {})]);
          for (const k of Object.keys(data)) expect(known.has(k), `${event} has unknown field ${k}`).toBe(true);
          expect(data.seq as number).toBeGreaterThan(lastSeq);
          lastSeq = data.seq as number;
        }
        expect(frames[0]?.event).toBe("message.started");
        expect(frames.at(-1)?.event).toBe("message.completed");
      });
    }
  }
});
