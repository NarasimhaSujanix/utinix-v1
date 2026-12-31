import { isValidElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { KnowledgeDocItem } from "services/api/knowledge";

const docs: KnowledgeDocItem[] = [
  { id: "a", name: "Schedule of charges 2019.pdf", status: "live", quality: 86, reason: "pp. 4, 9, 13 faded" },
  { id: "b", name: "Tariff Order 2026-27.pdf", status: "live", quality: 99 },
];

// The mock API has no count of unaccepted places: there a low score says a document needs a look.
const render = async (): Promise<string> => {
  vi.resetModules();
  vi.stubEnv("VITE_FEATURE_MOCK", "1");
  vi.stubEnv("VITE_REAL_CHAT", "0");
  const { default: KnowledgeQuality } = await import("./KnowledgeQuality");
  return renderToStaticMarkup(
    <KnowledgeQuality pagesCleanPct={97.8} tablesPct={94} docs={docs} canEdit onReplace={() => undefined} />,
  );
};

afterEach(() => { vi.unstubAllEnvs(); });

describe("KnowledgeQuality on the mock API", () => {
  it("still lists a document with a low score and its note", async () => {
    const html = await render();
    expect(html).toContain("Schedule of charges 2019.pdf");
    expect(html).toContain("pp. 4, 9, 13 faded");
    expect(html).not.toContain("Tariff Order 2026-27.pdf");
    expect(html).toContain("Upload a better scan");
    expect(html).toMatch(/>97\.8%</);
  });
});

/** The `onClick` of the button with this text. The component uses no hooks, so it can be called. */
const handler = (node: ReactNode, text: string): (() => void) | undefined => {
  if (Array.isArray(node)) return node.map((n: ReactNode) => handler(n, text)).find((h) => h !== undefined);
  if (!isValidElement<{ children?: ReactNode; onClick?: () => void }>(node)) return undefined;
  const { children, onClick } = node.props;
  if (onClick !== undefined && (Array.isArray(children) ? children : [children]).includes(text)) return onClick;
  return handler(children, text);
};

describe("KnowledgeQuality on the real backend", () => {
  const toCheck: KnowledgeDocItem = { id: "c", name: "Faded schedule.pdf", status: "live", quality: 62, toCheck: 3 };

  it("hands the document to the send-a-file-in flow when the action is used", async () => {
    vi.resetModules();
    vi.stubEnv("VITE_FEATURE_MOCK", "1");
    vi.stubEnv("VITE_REAL_CHAT", "1");
    const { default: KnowledgeQuality } = await import("./KnowledgeQuality");
    const onSendScan = vi.fn();
    const onReplace = vi.fn();
    const tree = KnowledgeQuality({ pagesCleanPct: 85, tablesPct: 50, docs: [toCheck, ...docs], canEdit: false, onReplace, onSendScan });
    handler(tree, "Upload a better scan")?.();
    expect(onSendScan).toHaveBeenCalledExactlyOnceWith(toCheck);
    expect(onReplace).not.toHaveBeenCalled();
  });
});
