// I-3: no tokens, HR data or consumer data in web storage. The BFF session cookie is HttpOnly, so
// the page never sees it; the only cookie a script may read is the double-submit CSRF token.
import type { Page } from "@playwright/test";
import { expect, signIn, test } from "./fixtures";

// A JWT, an OAuth bearer value, or a cookie or key named like a credential.
const TOKEN_SHAPED = /eyJ[\w-]+\.[\w-]+|bearer\s|access[_-]?token|id[_-]?token|refresh[_-]?token|utinix_session/i;

interface BrowserState {
  local: Record<string, string>;
  session: Record<string, string>;
  databases: string[];
  cookie: string;
}

async function browserState(page: Page): Promise<BrowserState> {
  return page.evaluate(async () => {
    const dump = (s: Storage): Record<string, string> =>
      Object.fromEntries(Array.from({ length: s.length }, (_, i) => s.key(i) ?? "").map((k) => [k, s.getItem(k) ?? ""]));
    // eslint-disable-next-line no-restricted-globals -- the test reads storage to prove it is empty
    const dbs = await indexedDB.databases();
    return {
      // eslint-disable-next-line no-restricted-globals -- as above
      local: dump(localStorage),
      // eslint-disable-next-line no-restricted-globals -- as above
      session: dump(sessionStorage),
      databases: dbs.map((d) => d.name ?? ""),
      cookie: document.cookie,
    };
  });
}

function expectNoTokens(state: BrowserState): void {
  expect(state.local, "localStorage must stay empty (I-3)").toEqual({});
  expect(state.session, "sessionStorage must stay empty (I-3)").toEqual({});
  expect(state.databases, "no IndexedDB databases (I-3)").toEqual([]);
  const readable = state.cookie
    .split(";")
    .map((c) => c.trim())
    .filter((c) => c !== "" && !c.startsWith("__Host-utinix_csrf="));
  expect(readable, "the page may read only the CSRF cookie (I-3)").toEqual([]);
  expect(state.cookie).not.toMatch(TOKEN_SHAPED);
}

test("signing in and using the app leaves no token in storage or document.cookie", async ({ page }) => {
  await signIn(page);
  expectNoTokens(await browserState(page));

  await page.goto("/chats");
  await expect(page.getByRole("main")).toBeVisible();
  await page.goto("/settings");
  await expect(page.getByRole("main")).toBeVisible();
  expectNoTokens(await browserState(page));
});
