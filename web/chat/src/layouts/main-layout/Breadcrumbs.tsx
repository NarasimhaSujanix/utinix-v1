import { Link, useLocation } from "react-router";
import useSWR from "swr";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import { sitemapForPathname } from "routes/sitemap";

const SETTINGS_LABELS: Record<string, string> = {
  profile: "Profile",
  usage: "My usage",
  prompts: "Saved prompts",
  appearance: "Appearance",
  memory: "Memory",
  styles: "Styles",
  capabilities: "Capabilities",
  notifications: "Notifications",
  desktop: "Desktop app",
  privacy: "Privacy & data",
};

interface Crumb {
  label: string;
  to?: string;
}

const VIEW_LABELS: Record<string, string> = {
  owned: "Owned by me",
  mine: "Made by me",
  gallery: "Ready-made",
  runs: "Runs",
  new: "New agent",
  review: "Waiting for my review",
  connected: "Connected",
  started: "Started by me",
  done: "Done",
  start: "Start something",
  shared: "Shared with me",
  archived: "Archived",
};

// Entity pages show the item's name, read from the same endpoint the page itself uses.
type Named = { name?: string; title?: string };
const useEntityName = (key: string | null): string | undefined => {
  const { data } = useSWR<Named>(key);
  return data?.name ?? data?.title;
};

const useCrumbs = (pathname: string): Crumb[] => {
  const seg = pathname.split("/").filter(Boolean);
  const [head = "", a] = seg;
  const entityKey =
    ({ project: "projects", artifact: "artifacts", assistant: "assistants", agent: "agents", run: "runs", task: "tasks" } as Record<string, string>)[head] ??
    (head === "knowledge" && a !== undefined && a !== "review" ? "knowledge" : undefined);
  const name = useEntityName(entityKey !== undefined && a !== undefined ? `/${entityKey}/${a}` : null);

  if (pathname === "/") return [{ label: "New chat" }];
  if (head === "chats" && a === "archived") return [{ label: "Chats", to: "/chats" }, { label: "Archived" }];
  if (head === "usecases") return [{ label: "Chats", to: "/chats" }, { label: "Use-case demos" }];
  if (head === "settings") {
    const key = a ?? "profile";
    return [{ label: "Settings", to: "/settings/profile" }, { label: SETTINGS_LABELS[key] ?? key }];
  }
  if (head === "projects" || head === "artifacts" || head === "scheduled") return [{ label: head === "scheduled" ? "Scheduled tasks" : head === "projects" ? "Projects" : "Artifacts" }];
  if (head === "project") return [{ label: "Projects", to: "/projects" }, { label: name ?? "Project" }];
  if (head === "artifact") return [{ label: "Artifacts", to: "/artifacts" }, { label: name ?? "Artifact" }];
  if (head === "assistants") return [{ label: "Assistants", to: "/assistants" }, { label: a === undefined ? "All" : (VIEW_LABELS[a] ?? a) }];
  if (head === "assistant") return [{ label: "Assistants", to: "/assistants" }, { label: "Owned by me", to: "/assistants/owned" }, { label: name ?? "Assistant" }];
  if (head === "agents") return a === undefined || a === "mine" ? [{ label: "Agents" }] : [{ label: "Agents", to: "/agents" }, { label: VIEW_LABELS[a] ?? a }];
  if (head === "agent") return [{ label: "Agents", to: "/agents" }, { label: name ?? "Agent" }];
  if (head === "run") return [{ label: "Agents", to: "/agents" }, { label: name ?? "Run" }];
  if (head === "knowledge") return a === undefined ? [{ label: "Knowledge" }] : [{ label: "Knowledge", to: "/knowledge" }, { label: a === "review" ? "Waiting for my review" : (name ?? "Collection") }];
  if (head === "connectors") return [{ label: "Connectors", to: "/connectors" }, { label: a === undefined ? "Directory" : (VIEW_LABELS[a] ?? a) }];
  if (head === "tasks") return a === undefined || a === "todo" ? [{ label: "Tasks" }] : [{ label: "Tasks", to: "/tasks" }, { label: VIEW_LABELS[a] ?? a }];
  if (head === "task") return [{ label: "Tasks", to: "/tasks" }, { label: name ?? "Task" }];
  if (head === "start") return [{ label: "Tasks", to: "/tasks" }, { label: "Start something" }];
  const section = sitemapForPathname(pathname);
  return [{ label: section?.name ?? "Page not found" }];
};

const Breadcrumbs = (): React.ReactElement => {
  const { pathname } = useLocation();
  const crumbs = useCrumbs(pathname);
  return (
    <Box component="nav" aria-label="Breadcrumb" sx={{ display: "flex", alignItems: "center", gap: 1, minWidth: 0, fontSize: 15 }}>
      {crumbs.map((c, i) => (
        <Box key={c.label} sx={{ display: "flex", alignItems: "center", gap: 1, minWidth: 0 }}>
          {i > 0 && <Box component="span" aria-hidden sx={{ color: "var(--color-mute)" }}>/</Box>}
          {c.to !== undefined ? (
            <Box component={Link} to={c.to} sx={{ color: "var(--color-text2)", textDecoration: "none", whiteSpace: "nowrap", "&:hover": { color: "var(--color-text)" } }}>
              {c.label}
            </Box>
          ) : (
            <Typography component="span" sx={{ fontWeight: 600, fontSize: 15, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {c.label}
            </Typography>
          )}
        </Box>
      ))}
    </Box>
  );
};

export default Breadcrumbs;
