// Utinix Admin console. Owner: Converse admin (Joel).
// Pages call the admin API through src/api; in development Mock Service Worker answers from src/mocks.
import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router";
import { Loading } from "./components";
import { AppShell } from "./layout/AppShell";
import { NotFoundPage } from "./pages/NotFoundPage";
import { pageRoutes } from "./pages/routes";

const ApiCataloguePage = lazy(() => import("./pages/ApiCataloguePage"));

export function App() {
  return (
    <AppShell>
      <Suspense fallback={<Loading />}>
        <Routes>
          {pageRoutes.map(({ path, Component }) => <Route key={path} path={path} element={<Component />} />)}
          <Route path="/assistants/library" element={<Navigate to="/assistants" replace />} />
          <Route path="/api-catalogue" element={<ApiCataloguePage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </Suspense>
    </AppShell>
  );
}
