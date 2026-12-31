// Browser checks for the chat SPA in mock mode (#96): the I-3 storage check and an axe smoke test.
// The app runs on Vite's dev server with VITE_FEATURE_MOCK=1, so MSW answers /api and no backend
// is needed. CI installs Playwright's Chromium; locally, PW_CHROME=1 uses the installed Chrome.
import { defineConfig } from "@playwright/test";

const port = Number(process.env.E2E_PORT ?? "5390");
const url = (at: number): string => `http://127.0.0.1:${String(at)}`;
const channel = process.env.PW_CHROME === "1" ? { channel: "chrome" } : {};

/** One dev server with these flags; the sign-in pages need one with their new layout on, too. */
const server = (at: number, env: Record<string, string>) => ({
  command: `vite --port ${String(at)} --strictPort --host 127.0.0.1 --bypass-lock`,
  cwd: "..",
  env: { VITE_FEATURE_MOCK: "1", E2E_CACHE_DIR: `node_modules/.vite-e2e-${String(at)}`, ...env },
  url: `${url(at)}/sign-in`,
  reuseExistingServer: !process.env.CI,
  timeout: 120_000,
});

export default defineConfig({
  testDir: ".",
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  timeout: 60_000,
  projects: [
    { name: "chat", use: { baseURL: url(port), ...channel } },
    // The same checks on the split sign-in layout (VITE_FEATURE_SIGN_IN_LAYOUT, src/config.ts).
    { name: "split", grep: /sign-in|signed-out/, use: { baseURL: url(port + 1), ...channel } },
  ],
  webServer: [server(port, {}), server(port + 1, { VITE_FEATURE_SIGN_IN_LAYOUT: "1" })],
});
