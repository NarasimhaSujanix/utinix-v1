import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import SuggestDocDialog, { scanReason } from "./SuggestDocDialog";

// A dialog draws into a portal, which a server render leaves out: draw its content in place.
vi.mock("@mui/material/Dialog", () => ({
  default: ({ open, children }: { open: boolean; children: ReactNode }) => (open ? <div role="dialog">{children}</div> : null),
}));

const render = (replaces?: string): string =>
  renderToStaticMarkup(<SuggestDocDialog open onClose={() => undefined} onSuggest={() => undefined} replaces={replaces} />);

describe("SuggestDocDialog", () => {
  it("asks for a document and a reason", () => {
    const html = render();
    expect(html).toContain("Suggest a document");
    expect(html).toContain("An owner reviews the file first.");
    expect(html).toMatch(/<textarea[^>]*><\/textarea>/);
    expect(html).not.toContain("scan");
  });

  it("for a better scan, names the document and says an owner decides", () => {
    const html = render("Faded schedule.pdf");
    expect(html).toContain("Send a better scan");
    expect(html).toContain("It goes to the collection&#x27;s owners for review");
    expect(html).toContain("does not replace Faded schedule.pdf by itself");
    expect(html).toMatch(/<textarea[^>]*>Better scan of Faded schedule\.pdf<\/textarea>/);
    expect(html).toContain("Send to review");
  });

  it("keeps the reason within what the server takes", () => {
    expect(scanReason("a.pdf")).toBe("Better scan of a.pdf");
    expect(scanReason("x".repeat(600))).toHaveLength(500);
  });
});
