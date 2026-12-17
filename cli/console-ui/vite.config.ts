import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// Utinix ops console. A static bundle: `cli/console.py` serves dist/ and the /api routes.
// In development Vite serves the page on :5175 and proxies /api to the console on :13080.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { proxy: { "/api": "http://127.0.0.1:13080" } },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 900 },
});
