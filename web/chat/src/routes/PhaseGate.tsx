import { Navigate, Outlet } from "react-router";
import { mockEnabled } from "config";

// DNR-06: features outside the current phase are hidden, never shown as demos. Until the backend
// serves them (and /me flags say so), their routes are only reachable while the mock API is on.
const PhaseGate = (): JSX.Element => (mockEnabled ? <Outlet /> : <Navigate to="/" replace />);

export default PhaseGate;
