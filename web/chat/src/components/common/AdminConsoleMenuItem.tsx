import MenuItem from "@mui/material/MenuItem";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import { Icon } from "@iconify/react";
import { useAuth } from "providers/AuthProvider";
import { canOpenAdminConsole } from "lib/adminConsole";
import { externalLinks } from "routes/paths";

interface Props {
  label: string;
  icon: string;
  onClick?: () => void;
}

// A plain link, same tab: the console may be another origin (VITE_ADMIN_URL), so not a router link.
// Renders nothing for people without an admin role.
const AdminConsoleMenuItem = ({ label, icon, onClick }: Props): JSX.Element | null => {
  const { me } = useAuth();
  if (!canOpenAdminConsole(me)) return null;
  return (
    <MenuItem component="a" href={externalLinks.adminConsole} onClick={onClick}>
      <ListItemIcon>
        <Icon icon={icon} width={18} />
      </ListItemIcon>
      <ListItemText primary={label} />
      <Icon icon="material-symbols:north-east-rounded" width={14} />
    </MenuItem>
  );
};

export default AdminConsoleMenuItem;
