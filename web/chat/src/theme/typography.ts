import type { TypographyVariantsOptions as TypographyOptions } from "@mui/material/styles";

// The chosen face first, then the shared stack (@utinix/design tokens.css): its Noto fonts draw the
// Indian scripts that DM Sans has no letters for.
export const buildTypography = (fontFamily = "DM Sans"): TypographyOptions => ({
  fontFamily: `"${fontFamily}", var(--font-sans, system-ui, sans-serif)`,
  htmlFontSize: 16,
  fontSize: 14,
  fontWeightRegular: 400,
  fontWeightMedium: 500,
  fontWeightBold: 700,
  h1: { fontSize: "2.25rem", fontWeight: 700, lineHeight: 1.15, letterSpacing: "-0.01em" },
  h2: { fontSize: "1.75rem", fontWeight: 700, lineHeight: 1.2, letterSpacing: "-0.005em" },
  h3: { fontSize: "1.375rem", fontWeight: 700, lineHeight: 1.25 },
  h4: { fontSize: "1.125rem", fontWeight: 700, lineHeight: 1.3 },
  h5: { fontSize: "1rem", fontWeight: 700, lineHeight: 1.35 },
  h6: { fontSize: "0.875rem", fontWeight: 700, lineHeight: 1.4 },
  subtitle1: { fontSize: "0.9375rem", fontWeight: 600, lineHeight: 1.45 },
  subtitle2: { fontSize: "0.8125rem", fontWeight: 600, lineHeight: 1.4 },
  body1: { fontSize: "0.9375rem", lineHeight: 1.55 },
  body2: { fontSize: "0.875rem", lineHeight: 1.5 },
  caption: { fontSize: "0.75rem", lineHeight: 1.4, letterSpacing: "0.005em" },
  button: { fontSize: "0.875rem", fontWeight: 600, textTransform: "none", letterSpacing: "0.005em" },
  overline: { fontSize: "0.6875rem", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em" },
});
