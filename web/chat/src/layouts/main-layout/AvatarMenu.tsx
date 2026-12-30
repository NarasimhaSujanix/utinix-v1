import { useNavigate } from "react-router";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Divider from "@mui/material/Divider";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import { useAuth } from "providers/AuthProvider";
import { paths } from "routes/paths";
import AdminConsoleMenuItem from "components/common/AdminConsoleMenuItem";
import { canOpenAdminConsole } from "lib/adminConsole";

interface Props {
  anchorEl: HTMLElement | null;
  onClose: () => void;
  onShortcuts?: () => void;
}

const AvatarMenu = ({ anchorEl, onClose, onShortcuts }: Props): React.ReactElement => {
  const navigate = useNavigate();
  const { me, user, signOut } = useAuth();

  const go = (to: string): void => {
    onClose();
    void navigate(to);
  };

  const doSignOut = (): void => {
    onClose();
    void signOut();
  };

  return (
    <Menu
      open={Boolean(anchorEl)}
      anchorEl={anchorEl}
      onClose={onClose}
      anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
      transformOrigin={{ vertical: "top", horizontal: "right" }}
      slotProps={{ paper: { sx: { minWidth: 260, borderRadius: 2 } } }}
    >
      <Box sx={{ px: 2, pt: 1.5, pb: 1 }}>
        <Typography variant="subtitle2" fontWeight={700}>
          {user?.name ?? "Signed out"}
        </Typography>
        <Typography variant="caption" color="text.secondary" noWrap display="block">
          {user?.email}
        </Typography>
      </Box>
      <Divider />
      <MenuItem onClick={() => {
        go(paths.settings("profile"));
      }}>
        <ListItemIcon>
          <Icon icon="material-symbols:person-outline-rounded" width={18} />
        </ListItemIcon>
        <ListItemText primary="Profile" />
      </MenuItem>
      <MenuItem onClick={() => {
        go(paths.settings("appearance"));
      }}>
        <ListItemIcon>
          <Icon icon="material-symbols:light-mode-outline-rounded" width={18} />
        </ListItemIcon>
        <ListItemText primary="Appearance" />
      </MenuItem>
      <MenuItem onClick={() => {
        go(paths.settings("memory"));
      }}>
        <ListItemIcon>
          <Icon icon="material-symbols:memory-rounded" width={18} />
        </ListItemIcon>
        <ListItemText primary="Memory" />
      </MenuItem>
      <MenuItem
        onClick={() => {
          onClose();
          onShortcuts?.();
        }}
      >
        <ListItemIcon>
          <Icon icon="material-symbols:keyboard-outline-rounded" width={18} />
        </ListItemIcon>
        <ListItemText primary="Keyboard shortcuts" />
      </MenuItem>
      {canOpenAdminConsole(me) && <Divider />}
      <AdminConsoleMenuItem
        label="Admin console"
        icon="material-symbols:admin-panel-settings-outline-rounded"
        onClick={onClose}
      />
      <Divider />
      <MenuItem onClick={doSignOut}>
        <ListItemIcon>
          <Icon icon="material-symbols:logout-rounded" width={18} />
        </ListItemIcon>
        <ListItemText primary="Sign out" />
      </MenuItem>
    </Menu>
  );
};

export default AvatarMenu;
