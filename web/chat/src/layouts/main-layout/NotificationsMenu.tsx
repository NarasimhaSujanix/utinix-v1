import { useState } from "react";
import useSWR from "swr";
import { Link as RouterLink } from "react-router";
import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import * as notificationsApi from "services/api/notifications";
import type { Notification } from "services/api/types";

interface NotificationItem extends Notification {
  icon?: string;
}

const relative = (iso: string): string => {
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60_000));
  if (mins < 1) return "Just now";
  if (mins < 60) return `${String(mins)} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${String(hours)} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "Yesterday" : `${String(days)} days ago`;
};

const NotificationsMenu = (): JSX.Element => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const { data, mutate } = useSWR<{ items: NotificationItem[] }>("/notifications");
  const items = data?.items ?? [];
  const unread = items.filter((n) => n.read !== true).length;
  const close = (): void => {
    setAnchor(null);
  };

  return (
    <>
      <IconButton
        aria-label="Notifications"
        aria-haspopup="menu"
        onClick={(e) => {
          setAnchor(e.currentTarget);
        }}
        sx={{ width: 40, height: 40, bgcolor: "var(--color-bg3)", color: "var(--color-text2)", "&:hover": { color: "var(--color-text)", bgcolor: "var(--color-bg3)" } }}
      >
        <Badge color="primary" variant="dot" invisible={unread === 0}>
          <Icon icon="material-symbols:notifications-outline-rounded" width={20} />
        </Badge>
      </IconButton>
      <Menu
        anchorEl={anchor}
        open={anchor !== null}
        onClose={close}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{ paper: { sx: { width: 380, maxWidth: "calc(100vw - 16px)", maxHeight: 480 } } }}
      >
        <Stack direction="row" sx={{ px: 2, py: 0.75, alignItems: "center" }}>
          <Typography sx={{ fontWeight: 700, flex: 1 }}>Notifications</Typography>
          <Button
            size="small"
            disabled={unread === 0}
            onClick={() => {
              void notificationsApi.readAll().then(() => mutate());
            }}
          >
            Mark all read
          </Button>
        </Stack>
        <Divider />
        {items.map((n) => (
          <MenuItem
            key={n.id}
            component={RouterLink}
            to={n.href ?? "/"}
            onClick={() => {
              close();
              if (n.read !== true) void notificationsApi.ack(n.id).then(() => mutate());
            }}
            sx={{ whiteSpace: "normal", py: 1.25, alignItems: "flex-start", gap: 1.5 }}
          >
            {n.icon !== undefined && <Icon icon={n.icon} width={18} style={{ marginTop: 2, flexShrink: 0 }} />}
            <Stack sx={{ flex: 1, minWidth: 0 }}>
              <Typography sx={{ fontWeight: n.read === true ? 400 : 600, fontSize: 14 }}>{n.title}</Typography>
              <Typography variant="caption" sx={{ color: "text.secondary" }}>
                {n.text !== undefined ? `${n.text} · ` : ""}
                {relative(n.at)}
              </Typography>
            </Stack>
            {n.read !== true && (
              <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: "var(--color-primary)", mt: 0.75, flexShrink: 0 }} />
            )}
          </MenuItem>
        ))}
        {items.length === 0 && (
          <Box sx={{ px: 2, py: 3, color: "text.secondary", textAlign: "center", fontSize: 14 }}>
            You&apos;re all caught up.
          </Box>
        )}
        <Divider />
        <MenuItem component={RouterLink} to="/settings/notifications" onClick={close}>
          <Icon icon="material-symbols:settings-outline-rounded" width={18} style={{ marginRight: 12 }} />
          Notification settings
        </MenuItem>
      </Menu>
    </>
  );
};

export default NotificationsMenu;
