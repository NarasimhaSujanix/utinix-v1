import Alert from "@mui/material/Alert";
import Snackbar from "@mui/material/Snackbar";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

type Severity = "success" | "error";
const Ctx = createContext<(message: string, severity?: Severity) => void>(() => undefined);

/** Shows the API's confirmation or error after an action. */
export function useNotify() {
  return useContext(Ctx);
}

export function NotifyProvider({ children }: { children: ReactNode }) {
  const [note, setNote] = useState<{ message: string; severity: Severity; n: number } | null>(null);
  const notify = useCallback((message: string, severity: Severity = "success") => {
    setNote((prev) => ({ message, severity, n: (prev?.n ?? 0) + 1 }));
  }, []);
  const value = useMemo(() => notify, [notify]);
  return (
    <Ctx.Provider value={value}>
      {children}
      <Snackbar key={note?.n} open={note !== null} autoHideDuration={4000} onClose={() => { setNote(null); }} anchorOrigin={{ vertical: "bottom", horizontal: "center" }}>
        <Alert severity={note?.severity ?? "success"} variant="filled" onClose={() => { setNote(null); }}>{note?.message}</Alert>
      </Snackbar>
    </Ctx.Provider>
  );
}
