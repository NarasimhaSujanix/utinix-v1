import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Avatar from "@mui/material/Avatar";
import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Drawer from "@mui/material/Drawer";
import IconButton from "@mui/material/IconButton";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import ListSubheader from "@mui/material/ListSubheader";
import MenuItem from "@mui/material/MenuItem";
import Popover from "@mui/material/Popover";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import useMediaQuery from "@mui/material/useMediaQuery";
import { useTheme } from "@mui/material/styles";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { Link as RouterLink, useLocation, useNavigate } from "react-router";
import * as accessApi from "../api/endpoints/access";
import * as assistantsApi from "../api/endpoints/assistants";
import * as integrationsApi from "../api/endpoints/integrations";
import * as monitoringApi from "../api/endpoints/monitoring";
import { useApiQuery } from "../api/hooks";
import { BrandLogo } from "../components/BrandLogo";
import { Icon } from "../components/Icon";
import { isLive, mocksOn } from "../config/capabilities";
import { detailSection, navSections as allSections, type NavSection } from "../config/navigation";
import { useSession } from "../session/SessionProvider";
import { swatches } from "../theme";
import { useColorMode } from "./colorMode";

const AVATAR = ["#4FBAB1", "#17403E"] as const;

const RAIL = 72;
const railButton = { borderRadius: "12px", width: 44, height: 44 } as const;
const circle = { width: 40, height: 40, bgcolor: "action.selected", color: "text.secondary", "&:hover": { color: "text.primary", bgcolor: "action.selected" } } as const;
const PANEL = 272;

export const pageHref = (section: string, page: string) =>
  section === "overview" ? "/" : section === "assistants" && page === "library" ? "/assistants" : `/${section}/${page}`;

/** Sections and pages that can be shown: with mocks off, only those on real endpoints (#54). */
const navSections: NavSection[] = allSections
  .map((s) => ({ ...s, pages: s.pages.filter((p) => isLive(pageHref(s.key, p.key))) }))
  .filter((s) => (s.key === "overview" ? isLive("/") : s.pages.length > 0));

/** Which section and page the current path belongs to. */
export function locate(pathname: string): { section: string; page: string } {
  const [, a = "", b = ""] = pathname.split("/");
  if (!a) return { section: "overview", page: "overview" };
  if (a === "assistants") return { section: "assistants", page: b || "library" };
  if (a === "quality" && (b === "testset" || b === "run")) return { section: "quality", page: `${b}s` };
  // Detail pages light up the list they came from, as in the mockup.
  const parent: Record<string, [string, string]> = { workflow: ["workflows", "all"], wfrun: ["workflows", "runs"], agent: ["agents", "registry"], agentrun: ["agents", "runs"], collection: ["knowledge", "collections"] };
  const up = parent[a];
  if (up) return { section: up[0], page: up[1] };
  const owner = detailSection[a];
  if (owner) return { section: owner, page: "" };
  return { section: a, page: b };
}

const searchItems = navSections.flatMap((s) =>
  s.key === "overview"
    ? mocksOn ? [{ group: "Sections", label: "Overview", to: "/" }, { group: "Sections", label: "API catalogue", to: "/api-catalogue" }] : []
    : s.pages.map((p) => ({ group: s.label, label: p.label, to: pageHref(s.key, p.key) })),
);

const STAGE_DOT: Record<string, string> = { Live: "success.main", Pilot: "secondary.main", "In testing": "warning.main", "Not started": "text.disabled" };

/** The assistants section lists every assistant by stage, and counts on Library, Staff-built and Owner changes. */
function useAssistantNav(on: boolean) {
  const q = useApiQuery(assistantsApi.listAssistants, undefined, undefined, { enabled: on && isLive("/assistants") });
  const v = on ? q.data : undefined;
  return {
    counts: v ? { library: String(v.total), staff: String(v.staffBuilt), owners: String(v.ownerChangesWaiting) } as Record<string, string> : {},
    stages: v ? (["Live", "Pilot", "In testing", "Not started"] as const).map((st) => ({ stage: st, items: v.items.filter((a) => a.status === st) })).filter((g) => g.items.length) : [],
  };
}

/** Overview only: the queues an admin clears most days, as in the mockup's side panel. */
function Shortcuts({ onNavigate }: { onNavigate: () => void }) {
  const approvals = useApiQuery(integrationsApi.listApprovals);
  const alerts = useApiQuery(monitoringApi.listAlerts);
  const open = alerts.data?.alerts.filter((a) => a.status === "Open").length;
  const requests = useApiQuery(accessApi.listRequests);
  const staff = useApiQuery(assistantsApi.listStaffAssistants);
  const toApprove = staff.data?.items.filter((x) => x.status === "Pending approval").length;
  const links: { to: string; icon: string; label: string; count?: string | number | undefined }[] = [
    { to: "/integrations/approvals", icon: "check", label: "Approvals waiting", count: approvals.data?.total },
    { to: "/monitoring/alerts", icon: "alert", label: "Open alerts", count: open },
    { to: "/access/requests", icon: "users", label: "Staff requests", count: requests.data?.total },
    { to: "/assistants/staff", icon: "bot", label: "Assistants to approve", count: toApprove },
    { to: "/access/reviews", icon: "shield", label: "Access review", count: "64%" },
  ];
  return (
    <List dense disablePadding aria-label="Shortcuts">
      <ListSubheader disableSticky sx={{ bgcolor: "transparent", lineHeight: "28px", mt: 1, px: 1.5, fontSize: 11.5, fontWeight: 600, textTransform: "uppercase", letterSpacing: ".06em" }}>Shortcuts</ListSubheader>
      {links.map((l) => (
        <ListItem key={l.to} disablePadding>
          <ListItemButton component={RouterLink} to={l.to} onClick={onNavigate} sx={{ mb: "1px" }}>
            <ListItemIcon sx={{ minWidth: 26, color: "inherit" }}><Icon name={l.icon} sx={{ fontSize: 16 }} /></ListItemIcon>
            <ListItemText sx={{ my: 0 }} primary={l.label} slotProps={{ primary: { noWrap: true, sx: { fontSize: 14 } } }} />
            {l.count !== undefined && l.count !== 0 ? <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{l.count}</Box> : null}
          </ListItemButton>
        </ListItem>
      ))}
    </List>
  );
}

function SectionPanel({ section, page, onNavigate }: { section: NavSection; page: string; onNavigate: () => void }) {
  const items = section.key === "overview"
    ? navSections.filter((s) => s.key !== "overview" && s.key !== "settings").map((s) => ({ key: s.key, icon: s.icon, label: s.label, to: pageHref(s.key, s.pages[0]?.key ?? ""), group: "" }))
    : section.pages.map((p) => ({ key: p.key, icon: p.icon, label: p.label, to: pageHref(section.key, p.key), group: p.group ?? "" }));
  const nav = useAssistantNav(section.key === "assistants");
  const { pathname } = useLocation();
  const subheader = (label: string) => <ListSubheader disableSticky sx={{ bgcolor: "transparent", lineHeight: "28px", mt: 1, px: 1.5, fontSize: 11.5, fontWeight: 600, textTransform: "uppercase", letterSpacing: ".06em" }}>{label}</ListSubheader>;
  return (
    <Box sx={{ px: 1.75, py: 2.25, display: "flex", flexDirection: "column", gap: 1.5, minHeight: "100%" }}>
      <Box>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <Typography variant="h2" sx={{ px: 0.5 }}>{section.key === "overview" ? "Utinix Admin" : section.label}</Typography>
          {section.key === "overview" ? <Chip label="Enterprise" size="small" color="secondary" variant="outlined" sx={{ height: 20, fontSize: 11 }} /> : null}
        </Box>
        {section.layer ? <Typography variant="caption" sx={{ px: 0.5, display: "block", color: "text.secondary" }}>{section.layer}</Typography> : null}
      </Box>
      <List dense disablePadding>
        {items.map((it, i) => {
          const header = it.group && it.group !== items[i - 1]?.group ? subheader(it.group) : null;
          const count = nav.counts[it.key];
          const selected = section.key !== "overview" && it.key === page;
          return (
            // A <ul> may hold only <li>: the subheader is one, and each link sits in a ListItem.
            <Fragment key={it.key}>
              {header}
              <ListItem disablePadding>
                <ListItemButton
                  component={RouterLink}
                  to={it.to}
                  selected={selected}
                  onClick={onNavigate}
                  aria-current={selected ? "page" : undefined}
                  sx={{ mb: "1px" }}
                >
                  <ListItemIcon sx={{ minWidth: 26, color: "inherit" }}><Icon name={it.icon} sx={{ fontSize: 16 }} /></ListItemIcon>
                  <ListItemText sx={{ my: 0 }} primary={it.label} slotProps={{ primary: { noWrap: true, sx: { fontSize: 14, fontWeight: selected ? 500 : 400 } } }} />
                  {count ? <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{count}</Box> : null}
                </ListItemButton>
              </ListItem>
            </Fragment>
          );
        })}
        {nav.stages.map((g) => (
          <Fragment key={g.stage}>
            {subheader(g.stage)}
            {g.items.map((a) => {
              const on = pathname === `/assistant/${a.id}` || pathname.startsWith(`/assistant/${a.id}/`);
              return (
                <ListItem key={a.id} disablePadding>
                  <ListItemButton component={RouterLink} to={`/assistant/${a.id}`} selected={on} onClick={onNavigate} aria-current={on ? "page" : undefined} sx={{ mb: "1px" }}>
                    <ListItemIcon sx={{ minWidth: 26 }}><Box component="span" sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: STAGE_DOT[a.status] }} /></ListItemIcon>
                    <ListItemText sx={{ my: 0 }} primary={a.name} slotProps={{ primary: { noWrap: true, sx: { fontSize: 14, fontWeight: on ? 500 : 400 } } }} />
                  </ListItemButton>
                </ListItem>
              );
            })}
          </Fragment>
        ))}
      </List>
      {section.key === "overview" ? <Shortcuts onNavigate={onNavigate} /> : null}
      {mocksOn ? <Box sx={{ mt: "auto", p: 1.5, bgcolor: "action.hover", borderRadius: "14px" }}>
        <Typography variant="body2" sx={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 1 }}>
          <Box component="span" sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: "success.main" }} />All systems normal
        </Typography>
        <Typography variant="caption" color="text.secondary">Primary DC, India · mock data</Typography>
      </Box> : null}
    </Box>
  );
}

/** The signed-in person from /api/v1/me (the demo identity on mocks), with Sign out. */
function UserMenu() {
  const { session, signOut, signingOut, signOutError } = useSession();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  if (session.state !== "admin" && session.state !== "demo") return null;
  const { person } = session;
  return (
    <>
      <Tooltip title={`${person.name} · ${person.role}`}>
        <IconButton
          aria-label={`Account: ${person.name}, ${person.role}`}
          aria-haspopup="dialog"
          aria-expanded={anchor ? "true" : "false"}
          onClick={(e) => { setAnchor(e.currentTarget); }}
          sx={{ p: 0 }}
        >
          <Avatar sx={{ width: 40, height: 40, fontSize: 13, fontWeight: 700, bgcolor: AVATAR[0], color: AVATAR[1] }}>{person.short}</Avatar>
        </IconButton>
      </Tooltip>
      <Popover
        open={anchor !== null}
        anchorEl={anchor}
        onClose={() => { setAnchor(null); }}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{ paper: { role: "dialog", "aria-label": "Account", sx: { p: 2, mt: 1, width: 280 } } }}
      >
        <Typography component="h2" sx={{ fontWeight: 600 }}>{person.name}</Typography>
        <Typography variant="body2" color="text.secondary">{session.state === "demo" ? `${person.role} · demo identity, mock data` : person.role}</Typography>
        {session.state === "admin" ? (
          <Button variant="outlined" fullWidth onClick={signOut} disabled={signingOut} sx={{ mt: 2 }}>{signingOut ? "Signing out…" : "Sign out"}</Button>
        ) : null}
        <Box role="status" aria-live="polite">
          {signOutError ? <Alert severity="error" sx={{ mt: 1.5 }}>Could not sign out: {signOutError}</Alert> : null}
        </Box>
      </Popover>
    </>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const theme = useTheme();
  const mobile = useMediaQuery(theme.breakpoints.down("md"));
  const [open, setOpen] = useState(false);
  const [env, setEnv] = useState("Production");
  const { mode, toggle } = useColorMode();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { section: secKey, page } = locate(pathname);
  const section = navSections.find((s) => s.key === secKey) ?? navSections[0];
  const c = swatches(mode);
  const pageLabel = section?.pages.find((p) => p.key === page)?.label;
  const crumb: [string, string] | null = section && section.key !== "overview" && pageLabel ? [section.label, pageLabel] : null;
  const searchRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); searchRef.current?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); };
  }, []);
  const rail = navSections.filter((s) => s.key !== "settings");
  const settings = navSections.find((s) => s.key === "settings");

  const railLink = (s: NavSection) => {
    const on = s.key === secKey;
    return (
      <Tooltip key={s.key} title={s.label} placement="right">
        <IconButton
          component={RouterLink}
          to={pageHref(s.key, s.pages[0]?.key ?? "")}
          aria-label={s.label}
          aria-current={on ? "page" : undefined}
          onClick={() => { setOpen(false); }}
          sx={{ ...railButton, color: on ? c.priT : "text.secondary", bgcolor: on ? c.priL : "transparent", "&:hover": { bgcolor: on ? c.priL : c.bg3, color: on ? c.priT : "text.primary" } }}
        >
          <Icon name={s.icon} />
        </IconButton>
      </Tooltip>
    );
  };

  const panel = section ? <SectionPanel section={section} page={page} onNavigate={() => { setOpen(false); }} /> : null;

  return (
    <Box sx={{ display: "flex", minHeight: "100vh", bgcolor: "background.default" }}>
      <Box
        component="nav"
        aria-label="Primary"
        sx={{ width: RAIL, flex: "none", bgcolor: c.bg2, display: { xs: "none", md: "flex" }, flexDirection: "column", alignItems: "center", gap: 0.75, py: 2, position: "sticky", top: 0, height: "100vh" }}
      >
        <Box component={RouterLink} to="/" aria-label="Utinix Admin home" sx={{ width: 40, height: 40, borderRadius: "10px", display: "block", mb: 1.75 }}>
          <BrandLogo size={40} />
        </Box>
        {rail.map(railLink)}
        <Box sx={{ flex: 1 }} />
        {mocksOn ? <Tooltip title="API catalogue" placement="right">
          <IconButton component={RouterLink} to="/api-catalogue" aria-label="API catalogue" sx={{ ...railButton, color: pathname === "/api-catalogue" ? c.priT : "text.secondary", bgcolor: pathname === "/api-catalogue" ? c.priL : "transparent" }}>
            <Icon name="code" />
          </IconButton>
        </Tooltip> : null}
        {settings ? railLink(settings) : null}
      </Box>

      {mobile ? (
        <Drawer open={open} onClose={() => { setOpen(false); }} slotProps={{ paper: { sx: { width: PANEL + RAIL, display: "flex", flexDirection: "row" } } }}>
          <Box sx={{ width: RAIL, display: "flex", flexDirection: "column", alignItems: "center", gap: 0.75, py: 2, bgcolor: c.bg2, overflowY: "auto" }}>
            {navSections.map(railLink)}
          </Box>
          <Box sx={{ flex: 1, overflowY: "auto" }}>{panel}</Box>
        </Drawer>
      ) : (
        <Box component="aside" aria-label="Section navigation" sx={{ width: PANEL, flex: "none", borderRight: 1, borderColor: "divider", position: "sticky", top: 0, height: "100vh", overflowY: "auto", bgcolor: "background.default" }}>
          {panel}
        </Box>
      )}

      <Box sx={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column" }}>
        <Box component="header" sx={{ position: "sticky", top: 0, zIndex: 10, display: "flex", alignItems: "center", gap: 1.5, px: { xs: 1.75, md: 3 }, height: 72, flex: "none", bgcolor: "background.default", borderBottom: 1, borderColor: "divider" }}>
          {mobile ? <IconButton aria-label="Open menu" onClick={() => { setOpen(true); }}><Icon name="menu" /></IconButton> : null}
          <Typography component="div" sx={{ flex: 1, minWidth: 0, display: "flex", alignItems: "center", gap: 1, fontSize: 15 }}>
            {crumb ? <><Box component="span" sx={{ color: "text.secondary", whiteSpace: "nowrap" }}>{crumb[0]}</Box><Box component="span" aria-hidden sx={{ color: "text.disabled" }}>/</Box></> : null}
            <Box component="span" sx={{ fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{crumb ? crumb[1] : section?.label ?? ""}</Box>
          </Typography>
          <Autocomplete
            size="small"
            options={searchItems}
            groupBy={(o) => o.group}
            getOptionLabel={(o) => o.label}
            onChange={(_, v) => { if (v) void navigate(v.to); }}
            popupIcon={null}
            sx={{ width: { xs: 160, md: 300 }, flex: "none", "& .MuiOutlinedInput-root": { borderRadius: "20px", bgcolor: c.bg3, height: 40, px: 1.5 }, "& .MuiOutlinedInput-notchedOutline": { border: 0 } }}
            renderInput={(params) => (
              <TextField
                {...params}
                inputRef={searchRef}
                placeholder="Search the console…"
                slotProps={{
                  ...params.slotProps,
                  input: { ...params.slotProps.input, startAdornment: <Icon name="search" sx={{ fontSize: 16, color: "text.secondary", mr: 0.5 }} />, endAdornment: <Box component="kbd" sx={{ display: { xs: "none", md: "block" }, fontSize: 11, color: "text.secondary", fontFamily: "inherit", border: 1, borderColor: "divider", borderRadius: 1, px: 0.75 }}>Ctrl K</Box> },
                  htmlInput: { ...params.slotProps.htmlInput, "aria-label": "Search the console", "aria-keyshortcuts": "Control+K" },
                }}
              />
            )}
          />
          {/* Environment, sovereign mode and alerts are mock values until
              Keystone and Pulse serve them, so they are hidden on the real API (#54). */}
          {mocksOn ? <>
          <TextField select size="small" value={env} onChange={(e) => { setEnv(e.target.value); }} sx={{ display: { xs: "none", sm: "block" }, "& .MuiOutlinedInput-root": { borderRadius: "16px", height: 32, bgcolor: c.okL, color: c.okT, fontSize: 13, fontWeight: 600 }, "& .MuiOutlinedInput-notchedOutline": { border: 0 } }} slotProps={{ htmlInput: { "aria-label": "Environment" } }}>
            {["Production", "Staging", "Development"].map((x) => <MenuItem key={x} value={x}>{x}</MenuItem>)}
          </TextField>
          <Chip icon={<Icon name="lock" sx={{ fontSize: 14, color: "inherit !important" }} />} label="Sovereign mode" size="small" sx={{ display: { xs: "none", lg: "flex" }, height: 32, borderRadius: "16px", bgcolor: c.secL, color: c.secT, fontSize: 13, fontWeight: 600 }} />
          </> : null}
          <Tooltip title={mode === "dark" ? "Light mode" : "Dark mode"}>
            <IconButton aria-label="Toggle dark mode" onClick={toggle} sx={circle}><Icon name={mode === "dark" ? "sun" : "moon"} sx={{ fontSize: 16 }} /></IconButton>
          </Tooltip>
          {mocksOn ? <>
          <IconButton aria-label="Open alerts" component={RouterLink} to="/monitoring/alerts" sx={circle}>
            <Badge color="primary" variant="dot"><Icon name="bell" sx={{ fontSize: 16 }} /></Badge>
          </IconButton>
          </> : null}
          <UserMenu />
        </Box>
        <Box component="main" id="content" tabIndex={-1} sx={{ flex: 1, px: { xs: 2.25, md: 5 }, pt: { xs: 3, md: 4 }, pb: 7, maxWidth: 1280, width: "100%", mx: "auto", outline: "none" }}>
          {children}
        </Box>
      </Box>
    </Box>
  );
}
