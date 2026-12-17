import { mockEnabled } from "config";

export type SectionKey =
  | "new"
  | "chats"
  | "assistants"
  | "tasks"
  | "agents"
  | "knowledge"
  | "projects"
  | "artifacts"
  | "scheduled"
  | "connectors"
  | "settings";

export interface SitemapItem {
  key: SectionKey;
  label: string;
  icon: string;
  path: string;
  group: "pin" | "work" | "build" | "data";
}

export interface SitemapGroup {
  id: "pin" | "work" | "build" | "data";
  label: string;
  items: SitemapItem[];
}

// Left-rail order follows the reference design: daily use first, then occasional tools.
const allRailItems: SitemapItem[] = [
  { key: "new", label: "New chat", icon: "material-symbols:add-rounded", path: "/", group: "pin" },
  { key: "chats", label: "Chats", icon: "material-symbols:chat-bubble-outline-rounded", path: "/chats", group: "pin" },
  { key: "assistants", label: "Assistants", icon: "material-symbols:grid-view-outline-rounded", path: "/assistants", group: "build" },
  { key: "tasks", label: "Tasks", icon: "material-symbols:account-tree-outline-rounded", path: "/tasks/started", group: "pin" },
  { key: "agents", label: "Agents", icon: "material-symbols:smart-toy-outline-rounded", path: "/agents/gallery", group: "build" },
  { key: "knowledge", label: "Knowledge", icon: "material-symbols:menu-book-outline-rounded", path: "/knowledge", group: "data" },
  { key: "projects", label: "Projects", icon: "material-symbols:folder-open-outline-rounded", path: "/projects", group: "work" },
  { key: "artifacts", label: "Artifacts", icon: "material-symbols:layers-outline-rounded", path: "/artifacts", group: "work" },
  { key: "scheduled", label: "Scheduled", icon: "material-symbols:schedule-outline-rounded", path: "/scheduled/active", group: "build" },
  { key: "connectors", label: "Connectors", icon: "material-symbols:power-outline-rounded", path: "/connectors", group: "data" },
];

// P0 serves chat only; every other section waits for its backend (DNR-06, ADR 0019).
const P0_SECTIONS = new Set<SectionKey>(["new", "chats", "settings"]);

export const railItems: SitemapItem[] = mockEnabled
  ? allRailItems
  : allRailItems.filter((i) => P0_SECTIONS.has(i.key));

const GROUP_LABEL: Record<SitemapGroup["id"], string> = {
  pin: "Pinned",
  work: "Work",
  build: "Build",
  data: "Data",
};

export const sitemap: SitemapGroup[] = (["pin", "work", "build", "data"] as const).map((id) => ({
  id,
  label: GROUP_LABEL[id],
  items: railItems.filter((i) => i.group === id),
}));

export interface SitemapMatch {
  key: SectionKey;
  name: string;
  path: string;
  icon: string;
}

const SECTION_PATTERNS: Array<[RegExp, SectionKey]> = [
  [/^\/$/, "new"],
  [/^\/(chats|chat)(\/|$)/, "chats"],
  [/^\/assistants?(\/|$)/, "assistants"],
  [/^\/(tasks?|start)(\/|$)/, "tasks"],
  [/^\/(agents?|run)(\/|$)/, "agents"],
  [/^\/knowledge(\/|$)/, "knowledge"],
  [/^\/projects?(\/|$)/, "projects"],
  [/^\/artifacts?(\/|$)/, "artifacts"],
  [/^\/scheduled(\/|$)/, "scheduled"],
  [/^\/connectors(\/|$)/, "connectors"],
  [/^\/settings(\/|$)/, "settings"],
];

/** The rail section that owns a pathname, or null for unknown routes (404). */
export const sectionForPathname = (pathname: string): SectionKey | null => {
  for (const [re, key] of SECTION_PATTERNS) if (re.test(pathname)) return key;
  return null;
};

export const sitemapForPathname = (pathname: string): SitemapMatch | null => {
  const key = sectionForPathname(pathname);
  if (key === null) return null;
  if (key === "settings") {
    return { key, name: "Settings", path: "/settings/profile", icon: "material-symbols:settings-outline-rounded" };
  }
  const hit = railItems.find((it) => it.key === key);
  return hit ? { key, name: hit.label, path: hit.path, icon: hit.icon } : null;
};
