import { Link as RouterLink, useLocation } from "react-router";
import useSWR from "swr";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import { useAuth } from "providers/AuthProvider";
import { sectionForPathname, type SectionKey } from "routes/sitemap";
import { externalLinks } from "routes/paths";
import type { ChatPage } from "services/api/types";
import UserAvatar from "./UserAvatar";

interface PanelLinkDef {
  to: string;
  label: string;
  icon?: string;
  count?: number | undefined;
  dot?: string;
  external?: boolean;
  match?: (pathname: string, search: string) => boolean;
}

interface PanelGroupDef {
  label?: string;
  items: PanelLinkDef[];
}

const PanelLink = ({ def }: { def: PanelLinkDef }): JSX.Element => {
  const { pathname, search } = useLocation();
  const active = def.match ? def.match(pathname, search) : pathname === def.to;
  const common = {
    display: "flex",
    alignItems: "center",
    gap: "10px",
    px: "12px",
    py: "8px",
    borderRadius: "10px",
    fontSize: 14,
    whiteSpace: "nowrap",
    overflow: "hidden",
    textDecoration: "none",
    color: active ? "var(--color-primary-t)" : "var(--color-text)",
    bgcolor: active ? "var(--color-primary-l)" : "transparent",
    fontWeight: active ? 500 : 400,
    "&:hover": { bgcolor: active ? "var(--color-primary-l)" : "var(--color-bg2)" },
  } as const;
  const inner = (
    <>
      {def.icon !== undefined && <Icon icon={def.icon} width={18} />}
      {def.dot !== undefined && (
        <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: def.dot, flexShrink: 0 }} />
      )}
      <Box component="span" sx={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>
        {def.label}
      </Box>
      {def.count !== undefined && (
        <Box component="span" sx={{ fontSize: 12, color: "var(--color-text3)" }}>
          {def.count}
        </Box>
      )}
      {def.external === true && <Icon icon="material-symbols:north-east-rounded" width={14} />}
    </>
  );
  return def.external === true ? (
    <Box component="a" href={def.to} target="_blank" rel="noopener" sx={common}>
      {inner}
    </Box>
  ) : (
    <Box component={RouterLink} to={def.to} aria-current={active ? "page" : undefined} sx={common}>
      {inner}
    </Box>
  );
};

const Group = ({ group }: { group: PanelGroupDef }): JSX.Element => (
  <Box sx={{ display: "flex", flexDirection: "column", gap: "1px", flexShrink: 0 }}>
    {group.label !== undefined && (
      <Typography
        sx={{
          fontSize: 11.5,
          fontWeight: 600,
          color: "var(--color-text3)",
          px: "12px",
          pb: "4px",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
        }}
      >
        {group.label}
      </Typography>
    )}
    {group.items.map((it) => (
      <PanelLink key={`${it.to}|${it.label}`} def={it} />
    ))}
  </Box>
);

const Header = ({
  title,
  action,
  badge,
}: {
  title: string;
  action?: { to: string; label: string } | undefined;
  badge?: string;
}): JSX.Element => (
  <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", px: "4px", py: "2px", flexShrink: 0 }}>
    <Typography component="h2" sx={{ fontSize: 20, fontWeight: 700 }}>
      {title}
    </Typography>
    {badge !== undefined && <Chip size="small" label={badge} sx={{ bgcolor: "var(--color-secondary-l)", color: "var(--color-secondary-t)", fontWeight: 500 }} />}
    {action !== undefined && (
      <IconButton component={RouterLink} to={action.to} aria-label={action.label} size="small">
        <Icon icon="material-symbols:add-rounded" width={20} />
      </IconButton>
    )}
  </Box>
);

const Hint = ({ icon, text }: { icon: string; text: string }): JSX.Element => (
  <Box
    sx={{
      mx: "12px",
      p: 1.5,
      borderRadius: 2,
      border: "1px solid var(--color-line)",
      display: "flex",
      flexDirection: "column",
      gap: 0.75,
      flexShrink: 0,
      color: "var(--color-text2)",
    }}
  >
    <Icon icon={icon} width={18} />
    <Typography variant="caption">{text}</Typography>
  </Box>
);

const PROJECT_DOT = ["var(--color-primary-t)", "var(--color-secondary-t)", "var(--color-ok-t)", "var(--color-warn-t)", "var(--color-err-t)"];

const ChatsPanel = ({ onSearch }: { onSearch: () => void }): JSX.Element => {
  const { data: active } = useSWR<ChatPage>("/chats?tab=active");
  const { data: archived } = useSWR<ChatPage>("/chats?tab=archived");
  const items = active?.items ?? [];
  const starred = items.filter((c) => c.starred === true);
  const recents = items.filter((c) => c.starred !== true).slice(0, 14);
  const chatLink = (c: { id: string; title: string }): PanelLinkDef => ({
    to: `/chat/${c.id}`,
    label: c.title,
    match: (p) => p === `/chat/${c.id}`,
  });
  return (
    <>
      <Header title="Utinix AI" badge="Enterprise" />
      <Button
        component={RouterLink}
        to="/"
        variant="contained"
        size="large"
        startIcon={<Icon icon="material-symbols:add-rounded" width={20} />}
        sx={{ flexShrink: 0, borderRadius: "12px" }}
      >
        New chat
      </Button>
      <Box
        component="button"
        type="button"
        onClick={onSearch}
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 1,
          height: 40,
          px: "14px",
          border: 0,
          borderRadius: "20px",
          bgcolor: "var(--color-bg3)",
          color: "var(--color-text2)",
          fontSize: 14,
          cursor: "pointer",
          flexShrink: 0,
          font: "inherit",
        }}
      >
        <Icon icon="material-symbols:search-rounded" width={18} />
        <Box component="span" sx={{ flex: 1, textAlign: "left", fontSize: 14 }}>
          Search chats
        </Box>
        <Box component="kbd" sx={{ fontFamily: "ui-monospace, monospace", fontSize: 11, px: 0.75, borderRadius: 1, border: "1px solid var(--color-line2)", bgcolor: "var(--color-surface)" }}>
          Ctrl K
        </Box>
      </Box>
      <Group
        group={{
          items: [
            { to: "/chats", label: "All chats", icon: "material-symbols:chat-bubble-outline-rounded", count: active?.items.length, match: (p) => p === "/chats" },
            { to: "/chats/archived", label: "Archived", icon: "material-symbols:inventory-2-outline-rounded", count: archived?.items.length },
            { to: "/projects", label: "Projects", icon: "material-symbols:folder-open-outline-rounded" },
            { to: "/artifacts", label: "Artifacts", icon: "material-symbols:grid-view-outline-rounded" },
          ],
        }}
      />
      {starred.length > 0 && <Group group={{ label: "Starred", items: starred.map(chatLink) }} />}
      <Group
        group={{
          label: "Recents",
          items: [
            ...recents.map(chatLink),
            { to: "/chats", label: "View all chats", match: () => false },
          ],
        }}
      />
    </>
  );
};

interface SimpleDef {
  title: string;
  action?: { to: string; label: string };
  groups: PanelGroupDef[];
  hint?: { icon: string; text: string };
}

const ARTIFACT_TYPES: Array<[string, string]> = [
  ["Document", "material-symbols:description-outline-rounded"],
  ["Dashboard", "material-symbols:bar-chart-rounded"],
  ["Code", "material-symbols:code-rounded"],
  ["Diagram", "material-symbols:layers-outline-rounded"],
  ["App", "material-symbols:bolt-rounded"],
  ["Report", "material-symbols:menu-book-outline-rounded"],
];

const SETTINGS_ITEMS: Array<[string, string, string]> = [
  ["profile", "Profile", "material-symbols:person-outline-rounded"],
  ["usage", "My usage", "material-symbols:bar-chart-rounded"],
  ["prompts", "Saved prompts", "material-symbols:bookmark-outline-rounded"],
  ["appearance", "Appearance", "material-symbols:light-mode-outline-rounded"],
  ["memory", "Memory", "material-symbols:memory-rounded"],
  ["styles", "Styles", "material-symbols:text-fields-rounded"],
  ["capabilities", "Capabilities", "material-symbols:bolt-rounded"],
  ["notifications", "Notifications", "material-symbols:notifications-outline-rounded"],
  ["desktop", "Desktop app", "material-symbols:dns-outline-rounded"],
  ["privacy", "Privacy & data", "material-symbols:lock-outline-rounded"],
];

const startsWithPath = (base: string) => (p: string): boolean => p === base || p.startsWith(`${base}/`);

const SimplePanel = ({ def }: { def: SimpleDef }): JSX.Element => (
  <>
    <Header title={def.title} action={def.action} />
    {def.groups.map((g, i) => (
      <Group key={g.label ?? String(i)} group={g} />
    ))}
    {def.hint !== undefined && <Hint icon={def.hint.icon} text={def.hint.text} />}
  </>
);

const ProjectsPanel = (): JSX.Element => {
  const { data } = useSWR<{ items: Array<{ id: string; name: string }> }>("/projects");
  const items = data?.items ?? [];
  return (
    <SimplePanel
      def={{
        title: "Projects",
        action: { to: "/projects", label: "Projects" },
        groups: [
          { items: [{ to: "/projects", label: "All projects", icon: "material-symbols:grid-view-outline-rounded", count: items.length }] },
          {
            label: "Your projects",
            items: items.map((p, i) => ({
              to: `/project/${p.id}/overview`,
              label: p.name,
              dot: PROJECT_DOT[i % PROJECT_DOT.length] ?? "var(--color-primary-t)",
              match: startsWithPath(`/project/${p.id}`),
            })),
          },
        ],
      }}
    />
  );
};

const ArtifactsPanel = (): JSX.Element => {
  const { data } = useSWR<{ items: Array<{ id: string; title?: string; name?: string }> }>("/artifacts");
  const items = data?.items ?? [];
  return (
    <SimplePanel
      def={{
        title: "Artifacts",
        groups: [
          {
            items: [
              { to: "/artifacts", label: "All artifacts", icon: "material-symbols:grid-view-outline-rounded", count: items.length },
              ...ARTIFACT_TYPES.map(([t, icon]) => ({ to: `/artifacts/${t}`, label: `${t}s`, icon })),
            ],
          },
          {
            label: "Recently opened",
            items: items.slice(0, 4).map((a) => ({
              to: `/artifact/${a.id}`,
              label: a.title ?? a.name ?? a.id,
              match: startsWithPath(`/artifact/${a.id}`),
            })),
          },
        ],
      }}
    />
  );
};

const STATIC_PANELS: Partial<Record<SectionKey, SimpleDef>> = {
  assistants: {
    title: "Assistants",
    groups: [
      {
        items: [
          { to: "/assistants", label: "All assistants", icon: "material-symbols:grid-view-outline-rounded" },
          { to: "/assistants/owned", label: "Owned by me", icon: "material-symbols:key-outline-rounded" },
          { to: "/assistants/mine", label: "Made by me", icon: "material-symbols:person-outline-rounded" },
        ],
      },
    ],
  },
  agents: {
    title: "Agents",
    action: { to: "/agents/new", label: "New agent" },
    groups: [
      {
        items: [
          { to: "/agents/gallery", label: "My agents", icon: "material-symbols:grid-view-outline-rounded" },
          { to: "/agents/templates", label: "Ready-made", icon: "material-symbols:auto-awesome-outline-rounded" },
          { to: "/agents/runs", label: "Runs", icon: "material-symbols:monitor-heart-outline-rounded" },
        ],
      },
    ],
    hint: {
      icon: "material-symbols:shield-outline-rounded",
      text: "Agents run as you, inside limits IT sets. They never release payments, disconnect consumers or touch grid systems.",
    },
  },
  tasks: {
    title: "Tasks",
    groups: [
      {
        items: [
          { to: "/tasks/todo", label: "To do", icon: "material-symbols:check-circle-outline-rounded" },
          { to: "/tasks/started", label: "Started by me", icon: "material-symbols:account-tree-outline-rounded" },
          { to: "/tasks/done", label: "Done", icon: "material-symbols:inventory-2-outline-rounded" },
          { to: "/tasks/start", label: "Start something", icon: "material-symbols:add-rounded" },
        ],
      },
    ],
    hint: { icon: "material-symbols:info-outline-rounded", text: "Tasks come from your organisation's workflows. The same tasks appear in the mobile app." },
  },
  knowledge: {
    title: "Knowledge",
    groups: [
      {
        items: [
          { to: "/knowledge", label: "All collections", icon: "material-symbols:menu-book-outline-rounded", match: (p) => p === "/knowledge" },
          { to: "/knowledge/review", label: "Waiting for my review", icon: "material-symbols:check-circle-outline-rounded" },
        ],
      },
    ],
    hint: { icon: "material-symbols:info-outline-rounded", text: "Collections are set up by IT. Owners and editors add documents here; anyone can suggest one." },
  },
  scheduled: {
    title: "Scheduled",
    groups: [
      {
        items: [
          { to: "/scheduled/active", label: "Active", icon: "material-symbols:play-arrow-outline-rounded" },
          { to: "/scheduled/paused", label: "Paused", icon: "material-symbols:pause-outline-rounded" },
        ],
      },
    ],
  },
  connectors: {
    title: "Connectors",
    groups: [
      {
        items: [
          { to: "/connectors", label: "Directory", icon: "material-symbols:power-outline-rounded", match: (p) => p === "/connectors" },
          { to: "/connectors/connected", label: "Connected", icon: "material-symbols:check-rounded" },
        ],
      },
      {
        label: "Categories",
        items: ["Data", "Documents", "Communication", "Work tracking", "Custom MCP"].map((c) => ({
          to: `/connectors/${encodeURIComponent(c)}`,
          label: c,
        })),
      },
    ],
  },
  settings: {
    title: "Settings",
    groups: [
      { items: SETTINGS_ITEMS.map(([k, label, icon]) => ({ to: `/settings/${k}`, label, icon })) },
      {
        label: "Workspace",
        items: [
          { to: "/connectors", label: "Connectors", icon: "material-symbols:power-outline-rounded" },
          { to: externalLinks.adminConsole, label: "Admin console", icon: "material-symbols:shield-outline-rounded", external: true },
        ],
      },
    ],
  },
};

const UserCard = ({ onOpenMenu }: { onOpenMenu: (el: HTMLElement) => void }): JSX.Element => {
  const { user, workspaces, activeWorkspaceId } = useAuth();
  const ws = workspaces.find((w) => w.id === activeWorkspaceId);
  return (
    <Box sx={{ mt: "auto", pt: 1, flexShrink: 0 }}>
      <Box
        component="button"
        type="button"
        aria-label="Account menu"
        onClick={(e: React.MouseEvent<HTMLElement>) => {
          onOpenMenu(e.currentTarget);
        }}
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 1.25,
          width: "100%",
          p: 1.25,
          textAlign: "left",
          border: "1px solid var(--color-line)",
          borderRadius: 3,
          bgcolor: "var(--color-surface)",
          color: "var(--color-text)",
          cursor: "pointer",
          font: "inherit",
        }}
      >
        <UserAvatar user={user} size={36} />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography sx={{ fontSize: 14, fontWeight: 600 }} noWrap>
            {user?.name ?? "Account"}
          </Typography>
          <Typography variant="caption" sx={{ color: "var(--color-text2)" }} noWrap component="div">
            {ws?.name ?? ""}
          </Typography>
        </Box>
        <Icon icon="material-symbols:expand-more-rounded" width={18} />
      </Box>
    </Box>
  );
};

const SectionPanel = ({
  collapsed,
  mobileOpen,
  onCloseMobile,
  onSearch,
  onOpenAccount,
}: {
  collapsed: boolean;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onSearch: () => void;
  onOpenAccount: (el: HTMLElement) => void;
}): JSX.Element => {
  const { pathname } = useLocation();
  const section = sectionForPathname(pathname);

  let body: JSX.Element;
  if (section === "projects") body = <ProjectsPanel />;
  else if (section === "artifacts") body = <ArtifactsPanel />;
  else if (section === "new" || section === "chats" || section === null) body = <ChatsPanel onSearch={onSearch} />;
  else {
    const def = STATIC_PANELS[section];
    body = def ? <SimplePanel def={def} /> : <ChatsPanel onSearch={onSearch} />;
  }

  return (
    <>
      {mobileOpen && (
        <Box
          onClick={onCloseMobile}
          sx={{ display: { xs: "block", md: "none" }, position: "fixed", inset: 0, bgcolor: "rgba(0,0,0,0.35)", zIndex: 1200 }}
        />
      )}
      <Box
        component="aside"
        aria-label="Section navigation"
        sx={{
          width: 272,
          flexShrink: 0,
          borderRight: "1px solid var(--color-line)",
          bgcolor: "var(--color-bg)",
          height: "100vh",
          position: "sticky",
          top: 0,
          overflowY: "auto",
          display: collapsed ? { xs: "flex", md: "none" } : "flex",
          flexDirection: "column",
          p: "18px 14px",
          gap: 2,
          zIndex: 1250,
          "@media (max-width:900px)": {
            position: "fixed",
            left: { xs: 56, sm: 72 },
            top: 0,
            transform: mobileOpen ? "none" : "translateX(-130%)",
            transition: "transform .18s",
            boxShadow: mobileOpen ? "0 8px 32px rgba(0,0,0,0.2)" : "none",
            display: "flex",
          },
        }}
      >
        {body}
        <UserCard onOpenMenu={onOpenAccount} />
      </Box>
    </>
  );
};

export default SectionPanel;
