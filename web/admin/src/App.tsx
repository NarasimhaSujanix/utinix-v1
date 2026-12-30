// Utinix Admin console. Owner: Converse admin (Joel).
// Pages call the admin API through src/api; in development Mock Service Worker answers from src/mocks.
import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router";
import { Loading } from "./components";
import { firstLiveRoute, isLive, mocksOn } from "./config/capabilities";
import { AppShell } from "./layout/AppShell";
import { NotFoundPage } from "./pages/NotFoundPage";
import { pageRoutes } from "./pages/routes";
import { SessionGate } from "./session/SessionGate";
import { SessionProvider } from "./session/SessionProvider";

const ApiCataloguePage = lazy(() => import("./pages/ApiCataloguePage"));

export function App() {
  // The console renders only for a signed-in admin (or the mock demo); otherwise a sign-in screen.
  return (
    <SessionProvider>
      <SessionGate>
        <AppShell>
          <Suspense fallback={<Loading />}>
            <Routes>
              {/* With mocks off, only pages backed by real endpoints have a route (#54). */}
              {pageRoutes.filter(({ path }) => isLive(path)).map(({ path, Component }) => <Route key={path} path={path} element={<Component />} />)}
              {isLive("/") ? null : <Route path="/" element={<Navigate to={firstLiveRoute} replace />} />}
              <Route path="/assistants/library" element={<Navigate to="/assistants" replace />} />
              {mocksOn ? <Route path="/api-catalogue" element={<ApiCataloguePage />} /> : null}
              <Route path="*" element={<NotFoundPage />} />
            </Routes>
          </Suspense>
        </AppShell>
      </SessionGate>
    </SessionProvider>
  );
}
