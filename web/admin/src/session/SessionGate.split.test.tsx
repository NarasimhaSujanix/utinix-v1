// The sign-in screens with VITE_FEATURE_SIGN_IN_LAYOUT=1: the picture on the left, as on
// Keycloak's pages, with the same buttons and links as the centred screens.
import { ThemeProvider } from "@mui/material/styles";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { makeTheme } from "../theme";
import type { Session } from "./session";
import { SessionGate } from "./SessionGate";
import { SessionContext } from "./SessionProvider";

vi.mock("../config/capabilities", async (real) => ({
  ...(await real<typeof import("../config/capabilities")>()),
  signInLayout: true,
}));

const person = { name: "Asha Patnaik", short: "AP", role: "No admin role" };

function render(session: Session, path = "/knowledge/collections") {
  const value = { session, signOut: () => undefined, signingOut: false, signOutError: "", retry: () => undefined };
  return renderToStaticMarkup(
    <ThemeProvider theme={makeTheme("light")}>
      <MemoryRouter initialEntries={[path]}>
        <SessionContext value={value}>
          <SessionGate><p>The console</p></SessionGate>
        </SessionContext>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe("SessionGate with the split sign-in layout", () => {
  it("signed out: the picture beside one console sign-in button, back to this page", () => {
    const html = render({ state: "signed-out" });
    expect(html).toMatch(/<header[^>]*>.*Utinix Admin.*<\/header>/s);
    expect(html.match(/<img[^>]*alt=""/g)).toHaveLength(2); // the mark and the picture are decorative
    expect(html).toMatch(/<main[^>]*>.*<h1[^>]*>Sign in to the admin console<\/h1>/s);
    expect(html).toContain('href="/auth/login?app=console&amp;return_to=%2Fknowledge%2Fcollections"');
    expect(html).toContain("Trouble signing in? Ask your IT help desk.");
    expect(html).not.toContain("The console");
  });

  it("keeps every other screen's words and links", () => {
    expect(render({ state: "workspace", person })).toContain("app=console");
    const noRole = render({ state: "no-role", person, withheld: ["platform_admin"] });
    expect(noRole).toContain("level=phr");
    expect(noRole).toContain('aria-live="polite"');
  });

  it("admin: renders the console, not a sign-in screen", () => {
    const html = render({ state: "admin", person: { ...person, role: "Platform admin" } });
    expect(html).toContain("The console");
    expect(html).not.toContain("<header");
  });
});
