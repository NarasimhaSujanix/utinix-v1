import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tsconfigPaths from "vite-tsconfig-paths";

// Static bundle only (web/AGENTS.md). In dev, MSW intercepts /api/* so the SPA runs
// without a backend; `make mock-api` still runs Prism against contracts/openapi/chat.yaml
// on :4010 for integration work. Set VITE_PROXY_TARGET to point the proxy at a running
// Weave server instead (see VITE_REAL_CHAT in src/config.ts).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const target = env.VITE_PROXY_TARGET ?? "http://127.0.0.1:4010";
  if (env.VITE_REAL_CHAT === "1" && !env.VITE_PROXY_TARGET) {
    // eslint-disable-next-line no-console -- dev-server startup warning, not browser code
    console.warn("[vite] VITE_REAL_CHAT=1 is set but VITE_PROXY_TARGET is not: real chat will hit the Prism mock at :4010.");
  }
  return {
    plugins: [react(), tsconfigPaths()],
    // The browser tests run two dev servers at once (e2e/playwright.config.ts): each needs its own.
    ...(process.env.E2E_CACHE_DIR ? { cacheDir: process.env.E2E_CACHE_DIR } : {}),
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        "/api": target,
        "/admin": target,
        "/auth": target,
      },
    },
    build: {
      sourcemap: true,
      chunkSizeWarningLimit: 900,
    },
  };
});
