import { Navigate, Outlet, useLocation } from "react-router";
import { sectionFlags, previewed, sectionForPathname } from "routes/sitemap";

// DNR-06: features outside the current phase are hidden, never shown as demos. Their routes are
// reachable while the mock API is on, or when VITE_FEATURE_SECTIONS switches their section on
// (ADR 0029); then they call the real API and show empty states until it serves them.
const PhaseGate = (): JSX.Element => {
  const { pathname } = useLocation();
  const key = sectionForPathname(pathname);
  return key !== null && previewed(key, sectionFlags) ? <Outlet /> : <Navigate to="/" replace />;
};

export default PhaseGate;
