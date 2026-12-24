import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import type { SxProps, Theme } from "@mui/material/styles";

/** Two-column layout used by the project tabs: main column plus a 320px side column. */
export const splitSx: SxProps<Theme> = {
  display: "grid",
  gap: 3,
  gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "minmax(0, 1fr) 320px" },
  alignItems: "start",
};

export const cardSx = {
  bgcolor: "var(--color-bg2)",
  borderRadius: "14px",
  p: 2.25,
} satisfies SxProps<Theme>;

export const cardTitleSx = { fontSize: 16, fontWeight: 600, lineHeight: 1.5, m: 0 } satisfies SxProps<Theme>;

/** Bordered table wrapper plus cell styles (14px text, 11px 14px padding). */
export const tableWrapSx: SxProps<Theme> = {
  overflowX: "auto",
  border: "1px solid var(--color-line)",
  borderRadius: "12px",
  "& table": { width: "100%", borderCollapse: "separate", borderSpacing: 0, fontSize: 14 },
  "& th, & td": {
    p: "11px 14px",
    borderBottom: "1px solid var(--color-line)",
    textAlign: "left",
    verticalAlign: "middle",
    fontSize: 14,
    lineHeight: 1.5,
    fontFamily: "inherit",
  },
  "& thead th": {
    bgcolor: "var(--color-bg2)",
    fontWeight: 600,
    fontSize: 13,
    color: "var(--color-text2)",
    whiteSpace: "nowrap",
  },
  "& tbody tr:last-child td, & tbody tr:last-child th": { borderBottom: 0 },
  "& tbody th": { fontWeight: 500 },
  "& tbody tr.click": { cursor: "pointer" },
  "& tbody tr.click:hover td, & tbody tr.click:hover th": { bgcolor: "var(--color-bg2)" },
};

type FileTone = "pri" | "sec" | "ok" | "warn" | "mut";
const fileTone: Record<string, FileTone> = { PDF: "pri", XLS: "ok", CSV: "ok", DOC: "sec", SP: "sec", SQL: "warn", IMG: "mut", TXT: "mut" };
const toneColors: Record<FileTone, [string, string]> = {
  pri: ["var(--color-primary-l)", "var(--color-primary-t)"],
  sec: ["var(--color-secondary-l)", "var(--color-secondary-t)"],
  ok: ["var(--color-ok-l)", "var(--color-ok-t)"],
  warn: ["var(--color-warn-l)", "var(--color-warn-t)"],
  mut: ["var(--color-bg3)", "var(--color-text2)"],
};
const colorsFor = (type: string): [string, string] => toneColors[fileTone[type] ?? "mut"];

/** Small file-type tag (reference `.ft`). */
export const FileTag = ({ type }: { type: string }): JSX.Element => {
  const [bg, fg] = colorsFor(type);
  return (
    <Box component="span" sx={{ display: "inline-block", fontSize: 10, fontWeight: 700, px: "6px", py: "2px", borderRadius: "4px", bgcolor: bg, color: fg, lineHeight: 1.5 }}>
      {type}
    </Box>
  );
};

/** Square file-type box (reference `fbox`, 34px). */
export const FileBox = ({ type, size = 34 }: { type: string; size?: number }): JSX.Element => {
  const [bg, fg] = colorsFor(type);
  return (
    <Box component="span" sx={{ width: size, height: size, borderRadius: "10px", display: "inline-flex", alignItems: "center", justifyContent: "center", fontSize: 10, fontWeight: 700, flexShrink: 0, bgcolor: bg, color: fg }}>
      {type}
    </Box>
  );
};

/** 6px usage bar with the caption below it (reference `.bar` + `.xs.mut`). */
export const UsageBar = ({ pct, children, maxWidth }: { pct: number; children?: ReactNode; maxWidth?: number }): JSX.Element => (
  <Box>
    <Box sx={{ maxWidth, height: 6, borderRadius: "3px", bgcolor: "var(--color-line2)", overflow: "hidden" }} role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Project capacity used">
      <Box sx={{ height: "100%", width: `${String(Math.max(0, Math.min(100, pct)))}%`, bgcolor: "var(--color-primary)", borderRadius: "3px" }} />
    </Box>
    {children !== undefined && <Box sx={{ mt: 0.75, fontSize: 12, lineHeight: 1.5, color: "var(--color-text2)" }}>{children}</Box>}
  </Box>
);

/** Form-field label/hint/input styles (reference `.fld`, `.inp`, `.sel`). */
export const fieldLabelSx = { fontSize: 13, fontWeight: 600, color: "var(--color-text)", lineHeight: 1.5 } satisfies SxProps<Theme>;
export const fieldHintSx = { fontSize: 12.5, color: "var(--color-text3)", lineHeight: 1.5 } satisfies SxProps<Theme>;
export const inputSx = {
  width: "100%",
  p: "10px 12px",
  borderRadius: "8px",
  border: "1px solid var(--color-line2)",
  bgcolor: "var(--color-surface)",
  fontSize: 14,
  fontFamily: "inherit",
  color: "var(--color-text)",
  lineHeight: 1.5,
  outline: "none",
  resize: "vertical",
  "&:focus": { borderColor: "var(--color-primary)" },
} satisfies SxProps<Theme>;

/** Short activity timestamp: "1h", "3d" (reference style). */
export const shortAgo = (iso: string): string => {
  const mins = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60_000));
  if (mins < 60) return `${String(Math.max(1, mins))}m`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${String(hrs)}h`;
  return `${String(Math.round(hrs / 24))}d`;
};

/** Neutral bordered button (reference `.btn`): dark text, hairline border. */
export const btnNeutralSx = {
  color: "var(--color-text)",
  borderColor: "var(--color-line)",
  bgcolor: "var(--color-bg)",
  "&:hover": { bgcolor: "var(--color-bg2)", borderColor: "var(--color-line)" },
} satisfies SxProps<Theme>;
