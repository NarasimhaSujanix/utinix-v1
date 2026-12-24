import { useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Divider from "@mui/material/Divider";
import ListItemIcon from "@mui/material/ListItemIcon";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import { Icon } from "@iconify/react";
import { useAuth } from "providers/AuthProvider";
import { externalLinks } from "routes/paths";

const WorkspaceSwitcher = (): JSX.Element => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const { workspaces, activeWorkspaceId, switchWorkspace } = useAuth();
  const current = workspaces.find((w) => w.id === activeWorkspaceId);
  const close = (): void => {
    setAnchor(null);
  };

  return (
    <>
      <Button
        variant="outlined"
        size="small"
        aria-haspopup="menu"
        aria-label={`${current?.name ?? "Workspace"}, switch workspace`}
        onClick={(e) => {
          setAnchor(e.currentTarget);
        }}
        startIcon={<Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: "var(--color-ok)" }} />}
        endIcon={<Icon icon="material-symbols:expand-more-rounded" width={18} />}
        sx={{ color: "var(--color-text)", borderColor: "var(--color-line2)", fontWeight: 500, whiteSpace: "nowrap", height: 40, borderRadius: "10px" }}
      >
        {current?.name ?? "Workspace"}
      </Button>
      <Menu
        anchorEl={anchor}
        open={anchor !== null}
        onClose={close}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{ paper: { sx: { minWidth: 260 } } }}
      >
        <Box sx={{ px: 2, py: 0.75, fontSize: 11.5, fontWeight: 600, color: "var(--color-text3)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
          Workspaces
        </Box>
        {workspaces.map((w) => (
          <MenuItem
            key={w.id}
            selected={w.id === activeWorkspaceId}
            onClick={() => {
              close();
              if (w.id !== activeWorkspaceId) void switchWorkspace(w.id);
            }}
          >
            <ListItemIcon>
              <Icon icon="material-symbols:layers-outline-rounded" width={18} />
            </ListItemIcon>
            <Box sx={{ flex: 1 }}>{w.name}</Box>
            {w.id === activeWorkspaceId && <Icon icon="material-symbols:check-rounded" width={18} />}
          </MenuItem>
        ))}
        <Divider />
        <MenuItem component="a" href={externalLinks.adminConsole} target="_blank" rel="noopener" onClick={close}>
          <ListItemIcon>
            <Icon icon="material-symbols:north-east-rounded" width={18} />
          </ListItemIcon>
          Manage workspaces (admin)
        </MenuItem>
      </Menu>
    </>
  );
};

export default WorkspaceSwitcher;
