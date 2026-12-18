import "@utinix/design/tokens.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { App } from "./App";
import { ApiError } from "./api/client";
import { NotifyProvider } from "./components";
import { ColorModeProvider } from "./layout/colorMode";

const root = document.getElementById("root");
if (!root) throw new Error("#root missing from index.html");

// Signed out, not allowed and bad requests are answers, not outages: retry only the rest, once.
const retry = (failures: number, error: Error) => failures < 1 && !(error instanceof ApiError && error.status < 500);
const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, retry } } });

async function start() {
  // The build-time constant itself, so a build without mocks drops the mock server entirely.
  if (__API_MOCKS__) {
    const { startMockServer } = await import("./mock-server/browser");
    await startMockServer();
  }
  createRoot(root as HTMLElement).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <ColorModeProvider>
            <NotifyProvider>
              <App />
            </NotifyProvider>
          </ColorModeProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  );
}

void start();
