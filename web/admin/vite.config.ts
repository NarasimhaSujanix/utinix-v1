import react from "@vitejs/plugin-react";
import { msw } from "msw/vite";
import { defineConfig, loadEnv } from "vite";

// Utinix Admin SPA. Static bundle only: no Node server in production; the API pod serves it.
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  // Mocks run in development (unless VITE_API_MOCKS=false) and in builds made with VITE_API_MOCKS=true.
  const mocks = command === "serve" ? env.VITE_API_MOCKS !== "false" : env.VITE_API_MOCKS === "true";
  return {
    // The msw plugin serves (and, for mock builds, emits) the Mock Service Worker script.
    plugins: [react(), ...(mocks ? [msw({ mode: "worker-only" })] : [])],
    server: {
      // With VITE_API_MOCKS=false, /admin and /api go to the Prism mock of contracts/openapi on :4010
      // (make mock-api), or to a local backend on that port.
      proxy: { "/api": "http://127.0.0.1:4010", "/admin": "http://127.0.0.1:4010" },
    },
  };
});
