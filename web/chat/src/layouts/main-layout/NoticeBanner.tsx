import { useState } from "react";
import useSWR from "swr";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import { Icon } from "@iconify/react";
import { useAuth } from "providers/AuthProvider";
import type { Banner } from "services/api/types";

// Workspace notices (no action) show above every page except a conversation, as in the mockup.
// Banners with an action (e.g. "Reconnect") stay on the page that owns them.
const NoticeBanner = (): JSX.Element | null => {
  const { activeWorkspaceId } = useAuth();
  const [dismissed, setDismissed] = useState<string[]>([]);
  const { data } = useSWR<Banner[]>(activeWorkspaceId ? `/workspaces/${activeWorkspaceId}/banners` : null);
  const notices = (data ?? []).filter((b) => b.actionHref === undefined && !dismissed.includes(b.id));
  if (notices.length === 0) return null;
  return (
    <>
      {notices.map((b) => {
        const colon = b.text.indexOf(":");
        return (
          <Stack
            key={b.id}
            role="status"
            direction="row"
            spacing={1.25}
            sx={{
              alignItems: "center",
              px: 3,
              py: 1.25,
              fontSize: 13.5,
              bgcolor: b.tone === "info" ? "var(--color-warn-l)" : "var(--color-info-l)",
              color: b.tone === "info" ? "var(--color-warn-t)" : "var(--color-info-t)",
            }}
          >
            <Icon icon="material-symbols:info-outline-rounded" width={18} />
            <Box sx={{ flex: 1 }}>
              {colon > 0 ? (
                <>
                  <b>{b.text.slice(0, colon)}:</b>
                  {b.text.slice(colon + 1)}
                </>
              ) : (
                b.text
              )}
            </Box>
            <IconButton size="small" aria-label="Dismiss" sx={{ color: "inherit" }} onClick={() => { setDismissed((d) => [...d, b.id]); }}>
              <Icon icon="material-symbols:close-rounded" width={18} />
            </IconButton>
          </Stack>
        );
      })}
    </>
  );
};

export default NoticeBanner;
