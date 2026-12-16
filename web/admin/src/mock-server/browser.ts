// Starts the mock API. Loaded only when VITE_API_MOCKS is on (see main.tsx).
// Normally Mock Service Worker intercepts real fetch calls, so they show in the browser's Network
// tab. Where a service worker cannot register (some embedded browsers, private modes), the same
// handlers answer in-process instead.
import { getResponse } from "msw";
import { setupWorker } from "msw/browser";
import { setTransport } from "../api/client";
import { handlers } from "./handlers";

export async function startMockServer() {
  try {
    await setupWorker(...handlers).start({ onUnhandledFrame: "bypass", quiet: true });
  } catch {
    setTransport(async (request) => (await getResponse(handlers, request)) ?? fetch(request));
  }
}
