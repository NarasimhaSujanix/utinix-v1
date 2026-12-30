import { ThemeProvider } from "@mui/material/styles";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { makeTheme } from "../theme";
import type { Session } from "./session";
import { SessionGate } from "./SessionGate";
import { SessionContext } from "./SessionProvider";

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

describe("SessionGate", () => {
  it("signed out: a sign-in screen whose one button starts a console sign-in back to this page", () => {
    const html = render({ state: "signed-out" });
    expect(html).toContain("<h1");
    expect(html).toContain("Sign in to the admin console");
    expect(html).toContain('href="/auth/login?app=console&amp;return_to=%2Fknowledge%2Fcollections"');
    expect(html).not.toContain("The console");
  });

  it("no admin role: says who is signed in and offers a different user", () => {
    const html = render({ state: "no-role", person, withheld: [] });
    expect(html).toContain("You are signed in as <strong>Asha Patnaik</strong>, who has no admin role.");
    expect(html).toContain("Sign in as a different user");
    expect(html).toContain('aria-live="polite"');
    expect(html).not.toContain("The console");
  });

  it("no admin role yet, for want of a security key: offers that sign-in", () => {
    const html = render({ state: "no-role", person, withheld: ["platform_admin"] });
    expect(html).toContain("platform admin role needs a stronger sign-in");
    expect(html).toContain("level=phr");
  });

  it("workspace session: asks for the console sign-in", () => {
    const html = render({ state: "workspace", person });
    expect(html).toContain("signed in to the staff workspace as <strong>Asha Patnaik</strong>");
    expect(html).toContain("app=console");
  });

  it("admin and demo: renders the console", () => {
    expect(render({ state: "admin", person: { ...person, role: "Platform admin" } })).toContain("The console");
    expect(render({ state: "demo", person: { ...person, role: "Platform admin" } })).toContain("The console");
  });
});
