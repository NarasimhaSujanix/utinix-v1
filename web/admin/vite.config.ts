import react from "@vitejs/plugin-react";
import { msw } from "msw/vite";
import { defineConfig, loadEnv } from "vite";

// Utinix Admin SPA. Static bundle only: no Node server in production; the API pod serves it.
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  // Mocks run in development (unless VITE_API_MOCKS=false) and in builds made with VITE_API_MOCKS=true.
  const mocks = command === "serve" ? env.VITE_API_MOCKS !== "false" : env.VITE_API_MOCKS === "true";
  // One target for the API: Prism (make mock-api) by default, or a local backend, e.g.
  // VITE_API_TARGET=http://127.0.0.1:8000 for the API on Spark A.
  const target = env.VITE_API_TARGET ?? "http://127.0.0.1:4010";
  return {
    // The flag is worked out once, here, and read by main.tsx and config/capabilities.ts (#54).
    // VITE_GATEWAY_LIVE=1 keeps the demo data everywhere else but reads the AI gateway pages from
    // the real API (src/api/live/gateway.ts), for a demo next to a running backend.
    // VITE_GUARDRAILS_LIVE=1 does the same for the Personal data and Topic rails pages.
    // VITE_FEATURE_SIGN_IN_LAYOUT=1: the sign-in screens with the picture, as on Keycloak's pages
    // and the chat app's (docs/flags.md). Off: the centred screens.
    define: {
      __API_MOCKS__: JSON.stringify(mocks),
      __GATEWAY_LIVE__: JSON.stringify(mocks && env.VITE_GATEWAY_LIVE === "1"),
      __GUARDRAILS_LIVE__: JSON.stringify(mocks && env.VITE_GUARDRAILS_LIVE === "1"),
      __SIGN_IN_LAYOUT__: JSON.stringify(env.VITE_FEATURE_SIGN_IN_LAYOUT === "1"),
    },
    // The msw plugin serves (and, for mock builds, emits) the Mock Service Worker script.
    plugins: [react(), ...(mocks ? [msw({ mode: "worker-only" })] : [])],
    server: {
      // Trailing slashes keep console routes such as /api-catalogue out of the proxy. /auth is the
      // Keystone sign-in, so the session cookie is set on this origin.
      proxy: { "/api/": target, "/admin/": target, "/auth/": target },
    },
  };
});
