import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";
import { SWRConfig } from "swr";
import "@utinix/design/tokens.css";
import "./index.css";
import { swrConfig } from "services/swr/fetcher";
import { SettingsProvider } from "providers/SettingsProvider";
import { ThemeProvider } from "providers/ThemeProvider";
import { LocalizationProvider } from "providers/LocalizationProvider";
import { NotistackProvider } from "providers/NotistackProvider";
import SettingsPanelProvider from "providers/SettingsPanelProvider";
import ChatProvider from "providers/ChatProvider";
import { router } from "routes/router";

// Plain text, no HTML: the message may contain the hostname.
const showBootError = (err: unknown): void => {
  const p = document.createElement("p");
  p.setAttribute("role", "alert");
  p.style.cssText = "margin:2rem;font:16px/1.5 system-ui,sans-serif";
  p.textContent = err instanceof Error ? err.message : String(err);
  (document.getElementById("root") ?? document.body).replaceChildren(p);
};

const boot = async (): Promise<void> => {
  // A static check, so production builds without the flag drop the whole mock layer (msw, handlers,
  // mock data) from the bundle; scripts/check-no-mock.mjs fails the build if any of it survives.
  if (import.meta.env.VITE_FEATURE_MOCK === "1") {
    const { startMockWorker } = await import("./mocks/start");
    try {
      await startMockWorker();
    } catch (err) {
      // Say so on the page rather than render an app with no API behind it; rethrow for the console.
      showBootError(err);
      throw err;
    }
  }

  const el = document.getElementById("root");
  if (el === null) throw new Error("#root not found");

  createRoot(el).render(
    <StrictMode>
      <SWRConfig value={swrConfig}>
        <SettingsProvider>
          <ThemeProvider>
            <LocalizationProvider>
              <NotistackProvider>
                <SettingsPanelProvider>
                  <ChatProvider>
                    <RouterProvider router={router} />
                  </ChatProvider>
                </SettingsPanelProvider>
              </NotistackProvider>
            </LocalizationProvider>
          </ThemeProvider>
        </SettingsProvider>
      </SWRConfig>
    </StrictMode>,
  );
};

void boot();
