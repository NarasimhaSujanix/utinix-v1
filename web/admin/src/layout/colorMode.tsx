import CssBaseline from "@mui/material/CssBaseline";
import { ThemeProvider } from "@mui/material/styles";
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { makeTheme, type Mode } from "../theme";

// Light/dark is kept in memory only: no web storage (I-3). It starts from the OS preference.
const Ctx = createContext<{ mode: Mode; toggle: () => void }>({ mode: "light", toggle: () => undefined });

export function useColorMode() {
  return useContext(Ctx);
}

export function ColorModeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<Mode>(() => (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const theme = useMemo(() => makeTheme(mode), [mode]);
  const value = useMemo(() => ({ mode, toggle: () => { setMode((m) => (m === "dark" ? "light" : "dark")); } }), [mode]);
  return (
    <Ctx.Provider value={value}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        {children}
      </ThemeProvider>
    </Ctx.Provider>
  );
}
