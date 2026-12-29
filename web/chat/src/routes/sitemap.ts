import { mockEnabled, previewSections } from "config";

export type SectionKey =
  | "new"
  | "chats"
  | "assistants"
  | "tasks"
  | "agents"
  | "knowledge"
  | "projects"
  | "artifacts"
  | "files"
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
export const allRailItems: SitemapItem[] = [
  { key: "new", label: "New chat", icon: "material-symbols:add-rounded", path: "/", group: "pin" },
  { key: "chats", label: "Chats", icon: "material-symbols:chat-bubble-outline-rounded", path: "/chats", group: "pin" },
  { key: "assistants", label: "Assistants", icon: "material-symbols:grid-view-outline-rounded", path: "/assistants", group: "build" },
  { key: "projects", label: "Projects", icon: "material-symbols:folder-open-outline-rounded", path: "/projects", group: "work" },
  { key: "files", label: "Files", icon: "material-symbols:draft-outline-rounded", path: "/files", group: "data" },
  { key: "knowledge", label: "Knowledge", icon: "material-symbols:menu-book-outline-rounded", path: "/knowledge", group: "data" },
  { key: "artifacts", label: "Artifacts", icon: "material-symbols:layers-outline-rounded", path: "/artifacts", group: "work" },
  { key: "tasks", label: "Tasks", icon: "material-symbols:account-tree-outline-rounded", path: "/tasks/todo", group: "pin" },
  { key: "agents", label: "Agents", icon: "material-symbols:smart-toy-outline-rounded", path: "/agents", group: "build" },
  { key: "scheduled", label: "Scheduled", icon: "material-symbols:schedule-outline-rounded", path: "/scheduled", group: "build" },
  { key: "connectors", label: "Connectors", icon: "material-symbols:power-outline-rounded", path: "/connectors", group: "data" },
];

// Sections whose backend exists; every other one waits for its own (DNR-06, ADR 0019), unless
// VITE_FEATURE_SECTIONS shows it ahead of time (ADR 0029).
const LIVE_SECTIONS: ReadonlySet<SectionKey> = new Set<SectionKey>(["new", "chats", "knowledge", "settings"]);

export interface SectionFlags {
  mock: boolean;
  sections: "all" | ReadonlySet<string>;
}

/** Whether an out-of-phase section is switched on; live sections are not this flag's business. */
export const previewed = (key: SectionKey, flags: SectionFlags): boolean =>
  flags.mock || flags.sections === "all" || (!LIVE_SECTIONS.has(key) && flags.sections.has(key));

export const visibleRail = (items: readonly SitemapItem[], flags: SectionFlags): SitemapItem[] =>
  items.filter((i) => LIVE_SECTIONS.has(i.key) || previewed(i.key, flags));

export const sectionFlags: SectionFlags = { mock: mockEnabled, sections: previewSections };

export const railItems: SitemapItem[] = visibleRail(allRailItems, sectionFlags);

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
  [/^\/(chats|chat|usecases)(\/|$)/, "chats"],
  [/^\/assistants?(\/|$)/, "assistants"],
  [/^\/(tasks?|start)(\/|$)/, "tasks"],
  [/^\/(agents?|run)(\/|$)/, "agents"],
  [/^\/knowledge(\/|$)/, "knowledge"],
  [/^\/projects?(\/|$)/, "projects"],
  [/^\/artifacts?(\/|$)/, "artifacts"],
  [/^\/files(\/|$)/, "files"],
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
