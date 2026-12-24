import { mockEnabled, mockPublic } from "config";
import { assertMockHostAllowed } from "./host";

export const startMockWorker = async (): Promise<void> => {
  if (!mockEnabled) return;
  assertMockHostAllowed(window.location.hostname, mockPublic);
  const { setupWorker } = await import("msw/browser");
  const { handlers } = await import("./handlers");
  const worker = setupWorker(...handlers);
  try {
    await worker.start({
      serviceWorker: { url: "/mockServiceWorker.js" },
      onUnhandledFrame: "bypass",
    });
  } catch (cause) {
    // No silent fallback to the real API: a mock build without its mock is broken, so say so.
    throw new Error("The mock API (MSW) failed to start, so this mock build cannot run.", { cause });
  }
};
