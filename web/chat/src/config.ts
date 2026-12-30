import type { AppConfig } from "types/config";

// Default UI preferences. Not persisted to browser storage (I-3); any user change calls
// PATCH /me/appearance, and the next page load reads it back from GET /me/appearance.
export const initialConfig: AppConfig = {
  themePreset: "light",
  fontFamily: "Noto Sans",
  fontSize: 15,
  textDirection: "ltr",
  locale: "en-IN",
  navigationMenuType: "sidenav",
  sidenavType: "default",
  sidenavCollapsed: false,
  enterToSend: true,
  showThinkingByDefault: false,
};

export const brand = {
  productName: "Utinix AI",
  productWorkspace: "Billing Operations",
  tagline: "Private AI workspace for utility staff",
  colors: {
    primary: "#9E3B3B",
    primaryDark: "#893434",
    primaryLight: "#F3E2E2",
    secondary: "#9F6F3C",
    secondaryLight: "#F1E9DE",
    ok: "#3A9E96",
    okLight: "#DAEDEA",
    warn: "#EDEBD9",
    warnText: "#71692A",
    err: "#F1DEE7",
    errText: "#893459",
    bg: "#FDFBFB",
    bg2: "#F3F1F1",
    bg3: "#E7E5E5",
    surface: "#FFFFFF",
    line: "#E7E5E5",
    line2: "#DCDADA",
    text: "#272424",
    text2: "#5E5A5A",
    text3: "#6B6767",
    mute: "#C9C6C6",
    onPrimary: "#FDFBFB",
  },
  radii: { sm: 8, md: 10, lg: 14, xl: 20 },
  layout: {
    railWidth: 72,
    panelWidth: 272,
    topbarHeight: 72,
    composerMaxWidth: 820,
  },
} as const;

export const apiBase: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "/api/v1";
export const mockEnabled = import.meta.env.VITE_FEATURE_MOCK === "1";
// Where the "Admin console" link goes. Production serves both apps from one origin, so the default is
// /admin; in dev and on the LAN the console is its own app, e.g. VITE_ADMIN_URL=https://192.168.0.127:5444.
const adminUrlFlag = ((import.meta.env.VITE_ADMIN_URL as string | undefined) ?? "").trim();
export const adminUrl: string = adminUrlFlag === "" ? "/admin" : adminUrlFlag;
// Out-of-phase sections on the real backend, for local review before their API exists (ADR 0029,
// DNR-06). VITE_FEATURE_SECTIONS="artifacts,projects" names sections, "all" shows every one. The
// pages call the real API, never mock data, so a section with no backend shows its empty state.
// Off by default; a mock build always shows everything. Names are the rail's section keys
// (routes/sitemap.ts SectionKey) and are read case-insensitively, so "Artifacts" and "ALL" work.
const sectionsFlag = ((import.meta.env.VITE_FEATURE_SECTIONS as string | undefined) ?? "").toLowerCase();
export const previewSections: "all" | ReadonlySet<string> =
  sectionsFlag.trim() === "all"
    ? "all"
    : new Set(sectionsFlag.split(",").map((s) => s.trim()).filter((s) => s !== ""));
// A mock build starts MSW only on localhost unless it also opts in to a public demo (the Amplify
// preview) with VITE_FEATURE_MOCK_PUBLIC=1 (issue #156, #54). See mocks/host.ts.
export const mockPublic = import.meta.env.VITE_FEATURE_MOCK_PUBLIC === "1";
// With VITE_REAL_CHAT=1 the mock API leaves what the real server has to it, through the dev proxy or
// the web server in front: stored chats, messages, uploads, the model list and Knowledge.
export const realChat = import.meta.env.VITE_REAL_CHAT === "1";
// The real API lists collections and files, and takes files from a knowledge owner. Suggesting,
// reviewing, removing and the About tab show with the mock API until their endpoints exist (ADR
// 0036; hidden, never a demo button).
export const knowledgeActions = mockEnabled && !realChat;
// For a machine where our own model does not run: leave it out of the model menu when the server
// offers another one. Off by default: ADR 0030 always lists our own model.
export const hideOwnModel = import.meta.env.VITE_HIDE_OWN_MODEL === "1";
// ADR 0026's client-side mirror: VITE_RICH_ANSWERS=0 renders Weave's plain text and ignores its
// answer blocks (notice blocks still show). Weave's UTINIX_WEAVE_ANSWER_SCHEMA decides what is sent.
export const richAnswers = import.meta.env.VITE_RICH_ANSWERS !== "0";
