import Box from "@mui/material/Box";
import Snackbar from "@mui/material/Snackbar";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { Icon } from "./Icon";

/** success: done (tick). info: a nudge, e.g. a missing field. warning: refused or risky. error: the call failed. */
export type Severity = "success" | "info" | "warning" | "error";
const Ctx = createContext<(message: string, severity?: Severity) => void>(() => undefined);
const icon: Record<Severity, string> = { success: "check", info: "info", warning: "alert", error: "alert" };

/** Shows the API's confirmation or error after an action. */
export function useNotify() {
  return useContext(Ctx);
}

/** As in the design: a dark pill at the bottom centre (inverted text and background), gone after 2.6 s. */
export function NotifyProvider({ children }: { children: ReactNode }) {
  const [note, setNote] = useState<{ message: string; severity: Severity; n: number } | null>(null);
  const notify = useCallback((message: string, severity: Severity = "success") => {
    setNote((prev) => ({ message, severity, n: (prev?.n ?? 0) + 1 }));
  }, []);
  const value = useMemo(() => notify, [notify]);
  const sev = note?.severity ?? "success";
  return (
    <Ctx.Provider value={value}>
      {children}
      <Snackbar key={note?.n} open={note !== null} autoHideDuration={sev === "error" ? 6000 : 2600} onClose={() => { setNote(null); }} anchorOrigin={{ vertical: "bottom", horizontal: "center" }} sx={{ bottom: { xs: 22, sm: 22 } }}>
        <Box
          role={sev === "error" || sev === "warning" ? "alert" : "status"}
          sx={{
            display: "flex", alignItems: "center", gap: 1, px: 2, py: 1.25, borderRadius: "10px", fontSize: 14,
            bgcolor: sev === "error" ? "error.main" : "text.primary", color: sev === "error" ? "error.contrastText" : "background.default",
            boxShadow: 8,
          }}
        >
          <Icon name={icon[sev]} fontSize="small" />
          {note?.message}
        </Box>
      </Snackbar>
    </Ctx.Provider>
  );
}
