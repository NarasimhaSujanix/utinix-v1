import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import { Icon } from "@iconify/react";
import { useAuth } from "providers/AuthProvider";
import Breadcrumbs from "./Breadcrumbs";
import WorkspaceSwitcher from "./WorkspaceSwitcher";
import NotificationsMenu from "./NotificationsMenu";
import ThemeToggler from "./ThemeToggler";
import UserAvatar, { initials } from "./UserAvatar";

const Topbar = ({
  onOpenMenu,
  onSearch,
  onOpenAccount,
}: {
  onOpenMenu: () => void;
  onSearch: () => void;
  onOpenAccount: (el: HTMLElement) => void;
}): JSX.Element => {
  const { user } = useAuth();
  return (
    <Box
      component="header"
      sx={{
        height: 72,
        flexShrink: 0,
        display: "flex",
        alignItems: "center",
        gap: 1.5,
        px: { xs: 1.75, md: 3 },
        borderBottom: "1px solid var(--color-line)",
        bgcolor: "var(--color-bg)",
        position: "sticky",
        top: 0,
        zIndex: 30,
      }}
    >
      <IconButton aria-label="Open menu" onClick={onOpenMenu} sx={{ display: { xs: "inline-flex", md: "none" } }}>
        <Icon icon="material-symbols:menu-rounded" width={22} />
      </IconButton>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Breadcrumbs />
      </Box>
      <Box
        component="button"
        type="button"
        aria-label="Search"
        onClick={onSearch}
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 1,
          height: 40,
          width: { xs: 40, xl: 300 },
          justifyContent: { xs: "center", xl: "flex-start" },
          px: { xs: 0, xl: "14px" },
          borderRadius: "20px",
          border: 0,
          bgcolor: "var(--color-bg3)",
          color: "var(--color-text2)",
          fontSize: 14,
          cursor: "pointer",
          font: "inherit",
        }}
      >
        <Icon icon="material-symbols:search-rounded" width={20} />
        <Box component="span" sx={{ display: { xs: "none", xl: "inline" }, flex: 1, textAlign: "left" }}>
          Search or jump to…
        </Box>
        <Box
          component="kbd"
          sx={{
            display: { xs: "none", xl: "inline" },
            fontFamily: "ui-monospace, monospace",
            fontSize: 11,
            px: 0.75,
            borderRadius: 1,
            border: "1px solid var(--color-line2)",
            bgcolor: "var(--color-surface)",
          }}
        >
          Ctrl K
        </Box>
      </Box>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
        <Box sx={{ display: { xs: "none", sm: "block" } }}>
          <WorkspaceSwitcher />
        </Box>
        <ThemeToggler />
        <NotificationsMenu />
        <Tooltip title="Account" arrow>
          <IconButton
            aria-label={`Account menu: ${initials(user)}`}
            aria-haspopup="menu"
            onClick={(e) => {
              onOpenAccount(e.currentTarget);
            }}
            sx={{ p: 0 }}
          >
            <UserAvatar user={user} size={40} />
          </IconButton>
        </Tooltip>
      </Box>
    </Box>
  );
};

export default Topbar;
