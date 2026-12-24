import { useEffect, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import { useSettings } from "providers/SettingsProvider";
import Rail from "./Rail";
import SectionPanel from "./SectionPanel";
import Topbar from "./Topbar";
import CommandPalette from "./CommandPalette";
import ShortcutsDialog from "./ShortcutsDialog";
import AvatarMenu from "./AvatarMenu";
import NoticeBanner from "./NoticeBanner";

const MainLayout = (): JSX.Element => {
  const { settings, update } = useSettings();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [accountAnchor, setAccountAnchor] = useState<HTMLElement | null>(null);
  const collapsed = settings.sidenavCollapsed;

  const [prevPath, setPrevPath] = useState(pathname);
  if (prevPath !== pathname) {
    setPrevPath(pathname);
    setMobileOpen(false);
  }

  const togglePanel = (): void => {
    if (window.innerWidth <= 900) setMobileOpen((v) => !v);
    else update({ sidenavCollapsed: !collapsed });
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      const tag = (document.activeElement?.tagName ?? "").toLowerCase();
      const typing = tag === "input" || tag === "textarea" || tag === "select";
      if (mod && key === "k") {
        e.preventDefault();
        setPaletteOpen(true);
      } else if (mod && e.shiftKey && key === "o") {
        e.preventDefault();
        void navigate("/");
      } else if (mod && key === "b") {
        e.preventDefault();
        togglePanel();
      } else if (e.key === "/" && !typing && !mod) {
        e.preventDefault();
        setPaletteOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  });

  return (
    <Box sx={{ display: "flex", minHeight: "100vh", bgcolor: "var(--color-bg)" }}>
      <Link
        href="#content"
        sx={{
          position: "absolute",
          left: -9999,
          "&:focus": { left: 8, top: 8, zIndex: 2000, bgcolor: "var(--color-surface)", p: 1, borderRadius: 1 },
        }}
      >
        Skip to content
      </Link>
      <Rail
        onTogglePanel={togglePanel}
        onShortcuts={() => {
          setShortcutsOpen(true);
        }}
      />
      <SectionPanel
        collapsed={collapsed}
        mobileOpen={mobileOpen}
        onCloseMobile={() => {
          setMobileOpen(false);
        }}
        onSearch={() => {
          setPaletteOpen(true);
        }}
        onOpenAccount={setAccountAnchor}
      />
      <Box component="main" sx={{ flex: 1, display: "flex", flexDirection: "column", minWidth: 0 }}>
        <Topbar
          onOpenMenu={() => {
            setMobileOpen(true);
          }}
          onSearch={() => {
            setPaletteOpen(true);
          }}
          onOpenAccount={setAccountAnchor}
        />
        {!pathname.startsWith("/chat/") && <NoticeBanner />}
        <Box id="content" tabIndex={-1} sx={{ flex: 1, minHeight: 0, outline: "none" }}>
          <Outlet />
        </Box>
      </Box>
      <CommandPalette
        open={paletteOpen}
        onClose={() => {
          setPaletteOpen(false);
        }}
      />
      <AvatarMenu
        anchorEl={accountAnchor}
        onClose={() => {
          setAccountAnchor(null);
        }}
        onShortcuts={() => {
          setShortcutsOpen(true);
        }}
      />
      <ShortcutsDialog
        open={shortcutsOpen}
        onClose={() => {
          setShortcutsOpen(false);
        }}
      />
    </Box>
  );
};

export default MainLayout;
