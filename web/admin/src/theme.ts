import { createTheme } from "@mui/material/styles";
export type Tone = "ok" | "warn" | "err" | "pri" | "sec" | "mut";

// Maroon and white palette from the utinix-admin mockup.
const light = {
  bg: "#FDFBFB", bg2: "#F3F1F1", bg3: "#E7E5E5", surface: "#FFFFFF", line: "#E7E5E5",
  text: "#272424", text2: "#5E5A5A",
  pri: "#9E3B3B", priL: "#F3E2E2", priT: "#893434",
  sec: "#9F6F3C", secL: "#F1E9DE", secT: "#6F4D29",
  ok: "#3A9E96", okL: "#DAEDEA", okT: "#2A7069",
  warnL: "#EDEBD9", warnT: "#71692A", errL: "#F1DEE7", errT: "#893459",
};
const dark: typeof light = {
  bg: "#171515", bg2: "#211E1E", bg3: "#2E2A2A", surface: "#1E1B1B", line: "#2E2A2A",
  text: "#F3F1F1", text2: "#C9C6C6",
  pri: "#BC5252", priL: "#401717", priT: "#F3C4C4",
  sec: "#CAA174", secL: "#402C18", secT: "#EBD3B5",
  ok: "#4FBAB1", okL: "#17403E", okT: "#A9E3DC",
  warnL: "#403C17", warnT: "#E6DC9A", errL: "#40182A", errT: "#EFB3CD",
};

export type Mode = "light" | "dark";
export const swatches = (mode: Mode) => (mode === "dark" ? dark : light);

/** Background and text colour for a status tone. */
export function toneColors(mode: Mode, tone: Tone): [string, string] {
  const c = swatches(mode);
  switch (tone) {
    case "ok": return [c.okL, c.okT];
    case "warn": return [c.warnL, c.warnT];
    case "err": return [c.errL, c.errT];
    case "pri": return [c.priL, c.priT];
    case "sec": return [c.secL, c.secT];
    case "mut": return [c.bg3, c.text2];
  }
}

export function makeTheme(mode: Mode) {
  const c = swatches(mode);
  return createTheme({
    palette: {
      mode,
      primary: { main: c.pri, contrastText: "#FDFBFB" },
      secondary: { main: c.sec },
      success: { main: c.ok },
      error: { main: mode === "dark" ? "#EFB3CD" : "#893459" },
      background: { default: c.bg, paper: c.surface },
      text: { primary: c.text, secondary: c.text2 },
      divider: c.line,
    },
    shape: { borderRadius: 10 },
    typography: {
      fontFamily: 'var(--font-sans, "Noto Sans", system-ui, sans-serif)',
      fontSize: 14,
      h1: { fontSize: 26, fontWeight: 700 },
      h2: { fontSize: 18, fontWeight: 700 },
      h3: { fontSize: 15, fontWeight: 700 },
      button: { textTransform: "none", fontWeight: 600 },
    },
    components: {
      MuiCard: { defaultProps: { variant: "outlined" }, styleOverrides: { root: { borderColor: c.line } } },
      MuiButton: { defaultProps: { disableElevation: true, size: "small" }, styleOverrides: { root: { borderRadius: 999 } } },
      MuiChip: { styleOverrides: { root: { fontWeight: 600, borderRadius: 6 } } },
      MuiTableCell: { styleOverrides: { root: { borderColor: c.line, fontSize: 13.5 }, head: { color: c.text2, fontWeight: 600, background: c.bg2 } } },
    },
  });
}
