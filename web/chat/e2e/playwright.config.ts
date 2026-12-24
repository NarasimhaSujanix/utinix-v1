// Browser checks for the chat SPA in mock mode (#96): the I-3 storage check and an axe smoke test.
// The app runs on Vite's dev server with VITE_FEATURE_MOCK=1, so MSW answers /api and no backend
// is needed. CI installs Playwright's Chromium; locally, PW_CHROME=1 uses the installed Chrome.
import { defineConfig } from "@playwright/test";

const port = Number(process.env.E2E_PORT ?? "5390");

export default defineConfig({
  testDir: ".",
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  timeout: 60_000,
  use: {
    baseURL: `http://127.0.0.1:${String(port)}`,
    ...(process.env.PW_CHROME === "1" ? { channel: "chrome" } : {}),
  },
  webServer: {
    command: `vite --port ${String(port)} --strictPort --host 127.0.0.1`,
    cwd: "..",
    env: { VITE_FEATURE_MOCK: "1" },
    url: `http://127.0.0.1:${String(port)}/sign-in`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
