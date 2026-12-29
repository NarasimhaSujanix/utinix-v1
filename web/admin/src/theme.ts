import { createTheme } from "@mui/material/styles";
export type Tone = "ok" | "warn" | "err" | "pri" | "sec" | "mut";

// Maroon and white palette from the utinix-admin mockup.
const light = {
  bg: "#FDFBFB", bg2: "#F3F1F1", bg3: "#E7E5E5", surface: "#FFFFFF", line: "#E7E5E5",
  text: "#272424", text2: "#5E5A5A",
  pri: "#9E3B3B", priD: "#893434", priL: "#F3E2E2", priT: "#893434",
  sec: "#9F6F3C", secL: "#F1E9DE", secT: "#6F4D29", secM: "#CAA174",
  ok: "#3A9E96", okL: "#DAEDEA", okT: "#2A7069",
  warnL: "#EDEBD9", warnT: "#71692A", errL: "#F1DEE7", errT: "#893459",
};
const dark: typeof light = {
  bg: "#171515", bg2: "#211E1E", bg3: "#2E2A2A", surface: "#1E1B1B", line: "#2E2A2A",
  text: "#F3F1F1", text2: "#C9C6C6",
  pri: "#BC5252", priD: "#C96262", priL: "#401717", priT: "#F3C4C4",
  sec: "#CAA174", secL: "#402C18", secT: "#EBD3B5", secM: "#9F6F3C",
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
    // Sizes and shapes follow the mockup's css/app.css (.card, .btn, .bdg, .tbl, .phead).
    shape: { borderRadius: 10 },
    typography: {
      fontFamily: 'var(--font-sans, "Noto Sans", system-ui, sans-serif)',
      fontSize: 14,
      h1: { fontSize: 30, fontWeight: 700, lineHeight: 1.25 },
      h2: { fontSize: 20, fontWeight: 700 },
      h3: { fontSize: 16, fontWeight: 600 },
      body1: { fontSize: 15 },
      body2: { fontSize: 14 },
      button: { textTransform: "none", fontWeight: 500, fontSize: 14 },
    },
    components: {
      // A panel is a filled card (.card); outlined cards (.card.o) keep the white surface.
      MuiCard: {
        defaultProps: { elevation: 0 },
        styleOverrides: { root: { borderRadius: 14, backgroundColor: c.bg2, backgroundImage: "none" } },
        variants: [{ props: { variant: "outlined" }, style: { backgroundColor: c.surface, borderColor: c.line } }],
      },
      MuiCardContent: { styleOverrides: { root: { padding: 18, "&:last-child": { paddingBottom: 18 } } } },
      MuiPaper: { styleOverrides: { outlined: { borderColor: c.line, borderRadius: 12 } } },
      MuiButton: {
        // As .btn: a bordered neutral button unless a page asks for the primary (contained) one.
        defaultProps: { disableElevation: true, variant: "outlined" },
        styleOverrides: {
          root: { borderRadius: 8, height: 38, padding: "0 14px", whiteSpace: "nowrap" },
          sizeSmall: { height: 32, padding: "0 10px", fontSize: 13 },
          outlined: { borderColor: c.line, color: c.text, backgroundColor: c.bg, "&:hover": { backgroundColor: c.bg2, borderColor: c.line } },
          contained: { "&:hover": { backgroundColor: c.priD } },
        },
      },
      MuiChip: { styleOverrides: { root: { fontWeight: 500, borderRadius: 99 } } },
      MuiOutlinedInput: { styleOverrides: { root: { borderRadius: 10 }, notchedOutline: { borderColor: c.line } } },
      MuiTableCell: {
        styleOverrides: {
          root: { borderColor: c.line, fontSize: 14, padding: "11px 14px" },
          head: { color: c.text2, fontWeight: 600, fontSize: 13, background: c.bg2, whiteSpace: "nowrap" },
        },
      },
      MuiTableRow: { styleOverrides: { root: { "&:last-child > td, &:last-child > th": { borderBottom: 0 } } } },
      MuiListItemButton: {
        styleOverrides: {
          root: {
            borderRadius: 10, padding: "8px 12px",
            "&:hover": { backgroundColor: c.bg2 },
            "&.Mui-selected, &.Mui-selected:hover": { backgroundColor: c.priL, color: c.priT },
          },
        },
      },
    },
  });
}
