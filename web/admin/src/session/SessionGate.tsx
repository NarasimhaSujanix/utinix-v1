// Full-page screens for a console that is not signed in as someone with a console role. The
// console itself (AppShell and pages) renders only for an admin session or the mock demo.
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import type { ReactNode } from "react";
import { useLocation } from "react-router";
// Copies: change deploy/keystone/themes/utinix/login/resources/img/sign-in-art.svg (the source)
// and web/chat/public/favicon.svg, then copy them here.
import art from "../assets/sign-in-art.svg";
import mark from "../assets/utinix-mark.svg";
import { BrandLogo } from "../components/BrandLogo";
import { signInLayout } from "../config/capabilities";
import { roleLabel, signInHref } from "./session";
import { useSession } from "./SessionProvider";

interface ScreenProps {
  title: string;
  children: ReactNode;
}

function CardScreen({ title, children }: ScreenProps) {
  return (
    <Box component="main" sx={{ minHeight: "100vh", display: "grid", placeItems: "center", px: 2, bgcolor: "background.default" }}>
      <Stack spacing={2.5} sx={{ maxWidth: 460, width: "100%", textAlign: "center", alignItems: "center" }}>
        <BrandLogo size={48} />
        <Typography variant="h1" component="h1" sx={{ fontSize: 24 }}>{title}</Typography>
        {children}
      </Stack>
    </Box>
  );
}

/** Picture on the left, the screen on the right: the layout of Keycloak's sign-in pages
 *  (deploy/keystone/themes/utinix) and the chat app's, so the steps of a sign-in look alike. */
export function SplitScreen({ title, children }: ScreenProps) {
  return (
    <Box sx={{ minHeight: "100vh", display: "flex", flexDirection: { xs: "column", md: "row" }, bgcolor: "background.default" }}>
      <Box
        component="header"
        sx={{
          width: { md: "50%" },
          p: { xs: 3, md: 5 },
          display: "flex",
          flexDirection: "column",
          alignItems: { xs: "center", md: "flex-start" },
          borderRight: { md: 1 },
          borderColor: { md: "divider" },
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
          <Box component="img" src={mark} alt="" sx={{ width: 36, height: 36 }} />
          <Typography component="span" sx={{ fontSize: 20, fontWeight: 700 }}>Utinix Admin</Typography>
        </Box>
        <Box component="img" src={art} alt="" sx={{ display: { xs: "none", md: "block" }, width: "76%", maxWidth: 560, m: "auto" }} />
        <Typography sx={{ display: { xs: "none", md: "block" }, alignSelf: "center", color: "text.secondary" }}>
          Admin console for Utinix AI
        </Typography>
      </Box>
      <Box
        component="main"
        sx={{ width: { md: "50%" }, flex: { xs: 1, md: "none" }, p: { xs: 3, md: 5 }, display: "flex", flexDirection: "column", alignItems: "center" }}
      >
        <Stack
          spacing={2.5}
          sx={{
            width: "100%",
            maxWidth: 480,
            my: "auto",
            alignItems: "stretch",
            // As on Keycloak's and the chat app's pages: full-width buttons, a focus ring easy to see.
            "& .MuiButton-root": { minHeight: 44, flex: 1 },
            "& .MuiButton-root:focus-visible": { outline: "3px solid", outlineColor: "text.primary", outlineOffset: "2px" },
          }}
        >
          <Typography variant="h1" component="h1" sx={{ fontSize: 28, fontWeight: 700, lineHeight: 1.5 }}>{title}</Typography>
          {children}
        </Stack>
        <Typography variant="body2" sx={{ color: "text.secondary", mt: 5 }}>Trouble signing in? Ask your IT help desk.</Typography>
      </Box>
    </Box>
  );
}

const Screen = signInLayout ? SplitScreen : CardScreen;

/** The sign-out status, read out when it changes. */
function SignOutStatus() {
  const { signingOut, signOutError } = useSession();
  return (
    <Box role="status" aria-live="polite" sx={{ minHeight: 24, width: "100%" }}>
      {signingOut ? <Typography color="text.secondary">Signing out…</Typography> : null}
      {signOutError ? <Alert severity="error">Could not sign out: {signOutError}</Alert> : null}
    </Box>
  );
}

function SwitchUser({ variant = "contained" }: { variant?: "contained" | "outlined" }) {
  const { signOut, signingOut } = useSession();
  return <Button variant={variant} onClick={signOut} disabled={signingOut}>Sign in as a different user</Button>;
}

export function SessionGate({ children }: { children: ReactNode }) {
  const { session, retry } = useSession();
  const { pathname, search } = useLocation();
  const returnTo = pathname + search;

  switch (session.state) {
    case "admin":
    case "demo":
      return <>{children}</>;
    case "loading":
      return (
        <Box component="main" role="status" aria-live="polite" sx={{ minHeight: "100vh", display: "grid", placeItems: "center" }}>
          <CircularProgress aria-label="Checking who is signed in" />
        </Box>
      );
    case "signed-out":
      return (
        <Screen title="Sign in to the admin console">
          <Typography color="text.secondary">Use your office account. Admin work needs a console sign-in with a second factor.</Typography>
          <Button variant="contained" href={signInHref(returnTo)}>Sign in</Button>
        </Screen>
      );
    case "workspace":
      return (
        <Screen title="Sign in to the admin console">
          <Typography color="text.secondary">
            You are signed in to the staff workspace as <strong>{session.person.name}</strong>. The admin console needs its own sign-in.
          </Typography>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
            <Button variant="contained" href={signInHref(returnTo)}>Sign in to the console</Button>
            <SwitchUser variant="outlined" />
          </Stack>
          <SignOutStatus />
        </Screen>
      );
    case "no-role":
      return (
        <Screen title="No admin role">
          <Typography>
            You are signed in as <strong>{session.person.name}</strong>, who has no admin role.
          </Typography>
          {session.withheld.length ? (
            <Typography color="text.secondary">
              Your {roleLabel(session.withheld).toLowerCase()} role needs a stronger sign-in, with a security key.
            </Typography>
          ) : (
            <Typography color="text.secondary">Ask a platform admin for the role you need, or sign in as someone who has one.</Typography>
          )}
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
            {session.withheld.length ? <Button variant="contained" href={signInHref(returnTo, "phr")}>Sign in with a security key</Button> : null}
            <SwitchUser variant={session.withheld.length ? "outlined" : "contained"} />
          </Stack>
          <SignOutStatus />
        </Screen>
      );
    case "error":
      return (
        <Screen title="Could not check who is signed in">
          <Alert severity="error" sx={{ width: "100%", textAlign: "left" }}>{session.error.message}</Alert>
          <Button variant="contained" onClick={retry}>Try again</Button>
        </Screen>
      );
  }
}
