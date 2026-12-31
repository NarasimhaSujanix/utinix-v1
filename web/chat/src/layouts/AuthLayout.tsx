// The page around sign-in and signed-out: a card in the middle, or with
// VITE_FEATURE_SIGN_IN_LAYOUT=1 a picture on the left and the content on the right, as on
// Keycloak's own pages (deploy/keystone/themes/utinix).
import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import { brand, signInLayout } from "config";
// A copy: change deploy/keystone/themes/utinix/login/resources/img/sign-in-art.svg, then copy it here.
import art from "../assets/sign-in-art.svg";

/** The page's one button: a comfortable target, and a focus ring that is easy to see. */
export const actionSx = {
  minHeight: 44,
  "&:focus-visible": { outline: "3px solid var(--color-text)", outlineOffset: "2px" },
};

interface Props {
  title: string;
  children: ReactNode;
}

const Title = ({ children }: { children: string }): JSX.Element => (
  <Typography component="h1" sx={{ fontSize: 28, fontWeight: 700, lineHeight: 1.5, mb: 1 }}>{children}</Typography>
);

const CardLayout = ({ title, children }: Props): JSX.Element => (
  <Box component="main" sx={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center", p: 3, bgcolor: "var(--color-bg)" }}>
    <Paper elevation={0} sx={{ p: 5, borderRadius: 4, width: "100%", maxWidth: 440, border: "1px solid var(--color-line)", bgcolor: "var(--color-surface)" }}>
      <Typography sx={{ fontWeight: 700, mb: 2 }}>{brand.productName}</Typography>
      <Title>{title}</Title>
      {children}
    </Paper>
  </Box>
);

const SplitLayout = ({ title, children }: Props): JSX.Element => (
  <Box sx={{ minHeight: "100vh", display: "flex", flexDirection: { xs: "column", md: "row" }, bgcolor: "var(--color-bg)" }}>
    <Box
      component="header"
      sx={{
        width: { md: "50%" },
        p: { xs: 3, md: 5 },
        display: "flex",
        flexDirection: "column",
        alignItems: { xs: "center", md: "flex-start" },
        borderRight: { md: "1px solid var(--color-line)" },
      }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
        <Box component="img" src="/favicon.svg" alt="" sx={{ width: 36, height: 36 }} />
        <Typography component="span" sx={{ fontSize: 20, fontWeight: 700 }}>{brand.productName}</Typography>
      </Box>
      <Box component="img" src={art} alt="" sx={{ display: { xs: "none", md: "block" }, width: "76%", maxWidth: 560, m: "auto" }} />
      <Typography sx={{ display: { xs: "none", md: "block" }, alignSelf: "center", color: "text.secondary" }}>
        {brand.tagline}
      </Typography>
    </Box>
    <Box
      component="main"
      sx={{ width: { md: "50%" }, flex: { xs: 1, md: "none" }, p: { xs: 3, md: 5 }, display: "flex", flexDirection: "column", alignItems: "center" }}
    >
      <Box sx={{ width: "100%", maxWidth: 480, my: "auto" }}>
        <Title>{title}</Title>
        {children}
      </Box>
      <Typography variant="body2" sx={{ color: "text.secondary", mt: 5 }}>
        Trouble signing in? Ask your IT help desk.
      </Typography>
    </Box>
  </Box>
);

const AuthLayout = signInLayout ? SplitLayout : CardLayout;

export default AuthLayout;
