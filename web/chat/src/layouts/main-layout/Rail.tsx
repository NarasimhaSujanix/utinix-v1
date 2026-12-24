import { useState } from "react";
import { Link as RouterLink, useLocation } from "react-router";
import Box from "@mui/material/Box";
import Divider from "@mui/material/Divider";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import UtinixMark from "./UtinixMark";
import { railItems, sectionForPathname } from "routes/sitemap";
import { externalLinks } from "routes/paths";

const itemSx = (active: boolean): Record<string, unknown> => ({
  width: 44,
  height: 44,
  flexShrink: 0,
  borderRadius: "12px",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  border: 0,
  cursor: "pointer",
  textDecoration: "none",
  color: active ? "var(--color-primary-t)" : "var(--color-text2)",
  bgcolor: active ? "var(--color-primary-l)" : "transparent",
  "&:hover": { bgcolor: active ? "var(--color-primary-l)" : "var(--color-bg3)", color: active ? "var(--color-primary-t)" : "var(--color-text)" },
});

const Rail = ({
  onTogglePanel,
  onShortcuts,
}: {
  onTogglePanel: () => void;
  onShortcuts: () => void;
}): JSX.Element => {
  const { pathname } = useLocation();
  const section = sectionForPathname(pathname);
  const [helpAnchor, setHelpAnchor] = useState<HTMLElement | null>(null);
  const closeHelp = (): void => {
    setHelpAnchor(null);
  };

  return (
    <Box
      component="nav"
      aria-label="Primary"
      sx={{
        width: { xs: 56, sm: 72 },
        flexShrink: 0,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: "6px",
        py: 2,
        bgcolor: "var(--color-bg2)",
        position: "sticky",
        top: 0,
        height: "100vh",
        zIndex: 40,
        overflowY: "auto",
        overflowX: "hidden",
      }}
    >
      <Box
        component={RouterLink}
        to="/"
        aria-label="Utinix AI home"
        sx={{
          width: 40,
          height: 40,
          flexShrink: 0,
          borderRadius: "12px",
          display: "flex",
          mb: "14px",
        }}
      >
        <UtinixMark size={40} />
      </Box>
      {railItems.map((item) => {
        const active = section === item.key;
        return (
          <Tooltip key={item.key} title={item.label} placement="right">
            <Box
              component={RouterLink}
              to={item.path}
              aria-label={item.label}
              aria-current={active ? "page" : undefined}
              sx={itemSx(active)}
            >
              <Icon icon={item.icon} width={22} />
            </Box>
          </Tooltip>
        );
      })}
      <Box sx={{ flex: 1 }} />
      <Tooltip title="Help" placement="right">
        <Box
          component="button"
          type="button"
          aria-label="Help"
          aria-haspopup="menu"
          onClick={(e: React.MouseEvent<HTMLElement>) => {
            setHelpAnchor(e.currentTarget);
          }}
          sx={itemSx(false)}
        >
          <Icon icon="material-symbols:help-outline-rounded" width={22} />
        </Box>
      </Tooltip>
      <Tooltip title="Settings" placement="right">
        <Box
          component={RouterLink}
          to="/settings/profile"
          aria-label="Settings"
          aria-current={section === "settings" ? "page" : undefined}
          sx={itemSx(section === "settings")}
        >
          <Icon icon="material-symbols:settings-outline-rounded" width={22} />
        </Box>
      </Tooltip>
      <Tooltip title="Toggle panel" placement="right">
        <Box component="button" type="button" aria-label="Toggle side panel" onClick={onTogglePanel} sx={itemSx(false)}>
          <Icon icon="material-symbols:left-panel-open-outline-rounded" width={22} />
        </Box>
      </Tooltip>
      <Menu
        anchorEl={helpAnchor}
        open={helpAnchor !== null}
        onClose={closeHelp}
        anchorOrigin={{ vertical: "top", horizontal: "right" }}
        transformOrigin={{ vertical: "bottom", horizontal: "left" }}
        slotProps={{ paper: { sx: { minWidth: 240 } } }}
      >
        <MenuItem
          onClick={() => {
            closeHelp();
            onShortcuts();
          }}
        >
          <ListItemIcon><Icon icon="material-symbols:keyboard-outline-rounded" width={18} /></ListItemIcon>
          <ListItemText primary="Keyboard shortcuts" />
        </MenuItem>
        <MenuItem component="a" href={externalLinks.docs} target="_blank" rel="noopener" onClick={closeHelp}>
          <ListItemIcon><Icon icon="material-symbols:menu-book-outline-rounded" width={18} /></ListItemIcon>
          <ListItemText primary="User guide" />
        </MenuItem>
        <MenuItem component="a" href={externalLinks.support} onClick={closeHelp}>
          <ListItemIcon><Icon icon="material-symbols:mail-outline-rounded" width={18} /></ListItemIcon>
          <ListItemText primary="Contact IT support" />
        </MenuItem>
        <Divider />
        <Typography variant="caption" sx={{ display: "block", px: 2, py: 0.75, color: "var(--color-text3)" }}>
          Utinix AI 2.4 · on-premise
        </Typography>
      </Menu>
    </Box>
  );
};

export default Rail;
