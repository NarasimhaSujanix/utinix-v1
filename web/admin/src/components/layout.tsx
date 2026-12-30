// Page structure: header, panels, columns, headings and copy.
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Breadcrumbs from "@mui/material/Breadcrumbs";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardContent from "@mui/material/CardContent";
import CircularProgress from "@mui/material/CircularProgress";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link as RouterLink, useLocation } from "react-router";
import { ApiError } from "../api/client";
import { signInHref } from "../session/session";
import { Icon } from "./Icon";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string | undefined; actions?: ReactNode }) {
  // As .phead: a long subtitle takes the row and the actions wrap below it.
  return (
    <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "flex-end", justifyContent: "space-between", gap: 2 }}>
      <Box sx={{ minWidth: 0 }}>
        <Typography variant="h1" component="h1">{title}</Typography>
        {subtitle ? <Typography color="text.secondary" sx={{ mt: 0.75 }}>{subtitle}</Typography> : null}
      </Box>
      {actions ? <Inline>{actions}</Inline> : null}
    </Box>
  );
}

/** Vertical rhythm for a page or a panel body. */
export function Section({ children, dense = false }: { children: ReactNode; dense?: boolean }) {
  return <Stack spacing={dense ? 1.25 : 2.5} sx={{ minWidth: 0 }}>{children}</Stack>;
}

export function Columns({ cols, children }: { cols: number; children: ReactNode }) {
  return (
    <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: `repeat(${String(Math.min(cols, 2))}, minmax(0, 1fr))`, lg: `repeat(${String(cols)}, minmax(0, 1fr))` }, "& > *": { minWidth: 0 } }}>
      {children}
    </Box>
  );
}

/** Main column and a narrower side column. */
export function Split({ children }: { children: ReactNode }) {
  return (
    <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", lg: "minmax(0, 2fr) minmax(0, 1fr)" }, alignItems: "start", "& > *": { minWidth: 0 } }}>
      {children}
    </Box>
  );
}

/** A filled card; `outlined` gives the white, bordered card the mockup uses for live figures. */
export function Panel({ title, aside, to, outlined = false, children }: { title?: string; aside?: ReactNode; to?: string; outlined?: boolean; children?: ReactNode }) {
  const body = (
    <CardContent sx={{ display: "flex", flexDirection: "column", gap: 1.25, height: "100%" }}>
      {title !== undefined || aside ? (
        <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
          <Typography variant="h3" component="h3" sx={{ flex: 1 }}>{title}</Typography>
          {aside ? <Inline>{aside}</Inline> : null}
        </Stack>
      ) : null}
      {children}
    </CardContent>
  );
  return <Card variant={outlined ? "outlined" : undefined} sx={{ height: "100%" }}>{to ? <CardActionArea component={RouterLink} to={to} sx={{ height: "100%" }}>{body}</CardActionArea> : body}</Card>;
}

export function Heading({ children, aside, level = 2 }: { children: ReactNode; aside?: ReactNode; level?: 2 | 3 }) {
  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: "center", mt: 1 }}>
      <Typography variant={level === 2 ? "h2" : "h3"} component={level === 2 ? "h2" : "h3"} sx={{ flex: 1 }}>{children}</Typography>
      {aside ? <Inline>{aside}</Inline> : null}
    </Stack>
  );
}

export function Inline({ children }: { children: ReactNode }) {
  return <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", minWidth: 0 }}>{children}</Box>;
}

export function Text({ children, muted = false, bold = false, code = false }: { children: ReactNode; muted?: boolean; bold?: boolean; code?: boolean }) {
  return (
    <Box
      component={code ? "code" : "span"}
      sx={{
        fontWeight: bold ? 700 : undefined,
        color: muted ? "text.secondary" : undefined,
        fontSize: muted || code ? 12.5 : undefined,
        ...(code ? { fontFamily: "ui-monospace, monospace", bgcolor: "action.hover", px: 0.5, borderRadius: 0.5 } : {}),
      }}
    >
      {children}
    </Box>
  );
}

export function CodeBlock({ children }: { children: string }) {
  return <Box component="pre" sx={{ m: 0, p: 1.5, borderRadius: 1, bgcolor: "#272424", color: "#E7E5E5", fontSize: 12.5, overflowX: "auto" }}>{children}</Box>;
}

/** A note in the page (.callout). "error" is the red variant for something that needs attention. */
export function Callout({ children, severity = "info" }: { children: ReactNode; severity?: "info" | "error" }) {
  return <Alert severity={severity} icon={<Icon name={severity === "error" ? "alert" : "info"} fontSize="small" />}>{children}</Alert>;
}

/** A page shown for information only: who makes the changes, and that the console cannot. */
export function ViewOnly({ children }: { children: ReactNode }) {
  return (
    <Card variant="outlined">
      <Stack direction="row" spacing={1.25} sx={{ alignItems: "center", px: 2, py: 1.25 }}>
        <Icon name="lock" fontSize="small" sx={{ color: "text.secondary" }} />
        <Typography variant="body2" sx={{ flex: 1 }}>{children}</Typography>
      </Stack>
    </Card>
  );
}

/** The Deployment pages share one note: the infrastructure team changes the environment, not the console. */
export function DeploymentViewOnly() {
  return <ViewOnly>View only. Changes to the environment are made by your IT infrastructure team on the servers, under your change process, and every change is recorded in the audit log.</ViewOnly>;
}

export function Loading() {
  return <Box sx={{ display: "grid", placeItems: "center", py: 6 }}><CircularProgress aria-label="Loading" /></Box>;
}

/** A failed call. Signed out and not allowed are states of their own, not errors to retry. */
export function LoadError({ error }: { error: Error }) {
  const { pathname, search } = useLocation();
  if (error instanceof ApiError && error.status === 401) {
    return (
      <Alert severity="warning" action={<Button color="inherit" size="small" href={signInHref(pathname + search)}>Sign in</Button>}>
        You are signed out. Sign in to see this page.
      </Alert>
    );
  }
  if (error instanceof ApiError && error.status === 403 && error.code !== "csrf_failed") {
    return <Alert severity="warning">You do not have access to this. Ask a platform admin for the role it needs.</Alert>;
  }
  return <Alert severity="error">Could not load this data: {error.message}</Alert>;
}

/** Renders children once a query has data; shows loading and error states otherwise. */
export function Loadable<T>({ query, children }: { query: UseQueryResult<T>; children: (data: T) => ReactNode }) {
  if (query.isPending) return <Loading />;
  if (query.isError) return <LoadError error={query.error} />;
  return <>{children(query.data)}</>;
}

/** Path back to the list a detail page was opened from. */
export function Crumbs({ items }: { items: { label: string; to: string }[] }) {
  return (
    <Breadcrumbs aria-label="Breadcrumb">
      {items.map((c) => <Link key={c.to} component={RouterLink} to={c.to} underline="hover" color="inherit">{c.label}</Link>)}
    </Breadcrumbs>
  );
}
