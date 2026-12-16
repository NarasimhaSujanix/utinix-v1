import "@utinix/design/tokens.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { App } from "./App";
import { NotifyProvider } from "./components";
import { ColorModeProvider } from "./layout/colorMode";

const root = document.getElementById("root");
if (!root) throw new Error("#root missing from index.html");

const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, retry: 1 } } });

// Mocks are on in development unless VITE_API_MOCKS=false; production builds use the real API
// unless built with VITE_API_MOCKS=true (for demos).
const useMocks = import.meta.env.VITE_API_MOCKS === "true" || (import.meta.env.DEV && import.meta.env.VITE_API_MOCKS !== "false");

async function start() {
  if (useMocks) {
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
