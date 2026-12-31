import { defineConfig } from "vitest/config";

// Unit tests run in Node, without a browser: pages render to static markup, and the API client is
// tested at its transport (src/api/client.ts setTransport). Mocks are off, as in a real build.
export default defineConfig({
  define: { __API_MOCKS__: "false", __GATEWAY_LIVE__: "false", __GUARDRAILS_LIVE__: "false", __SIGN_IN_LAYOUT__: "false" },
  test: { environment: "node", include: ["src/**/*.test.{ts,tsx}"] },
});
