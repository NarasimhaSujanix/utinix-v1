import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tsconfigPaths from "vite-tsconfig-paths";

// Static bundle only (web/AGENTS.md). In dev, MSW intercepts /api/* so the SPA runs
// without a backend; `make mock-api` still runs Prism against contracts/openapi/chat.yaml
// on :4010 for integration work.
export default defineConfig({
  plugins: [react(), tsconfigPaths()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": "http://127.0.0.1:4010",
      "/admin": "http://127.0.0.1:4010",
      "/auth": "http://127.0.0.1:4010",
    },
  },
  build: {
    sourcemap: true,
    chunkSizeWarningLimit: 900,
  },
});
