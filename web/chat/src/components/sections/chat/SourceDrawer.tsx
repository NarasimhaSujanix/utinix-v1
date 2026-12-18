import { Icon } from "@iconify/react";
import { Box, Button, Chip, Drawer, IconButton, Stack, Typography } from "@mui/material";
import useSWR from "swr";
import { useChat } from "providers/ChatProvider";
import type { Source } from "services/api/types";

interface Props {
  openId: string | null;
  onClose: () => void;
}

const kindLabel: Record<Source["kind"], string> = {
  "db-table": "Database table",
  "pdf-project": "Project knowledge",
  "pdf-attached": "Attached PDF",
  "sharepoint-doc": "SharePoint document",
  "knowledge-article": "Knowledge article",
};

const SourceDrawer = ({ openId, onClose }: Props): JSX.Element => {
  // A cited source arrives with the answer (SSE citation, or GET /chats/{id}); fetch only others.
  const { citationsById: known } = useChat();
  const local = openId ? known[openId] : undefined;
  const { data: fetched } = useSWR<Source>(openId && !local ? `/sources/${openId}` : null);
  const data = local ?? fetched;
  return (
    <Drawer anchor="right" open={Boolean(openId)} onClose={onClose}>
      <Box sx={{ width: 460, maxWidth: "100vw", display: "flex", flexDirection: "column", height: "100%" }}>
        <Stack
          direction="row"
          spacing={1.5}
          sx={{ alignItems: "center", p: 2.25, borderBottom: "1px solid var(--color-line)" }}
        >
          <Icon icon="material-symbols:menu-book-outline-rounded" width={22} />
          <Typography variant="h6" sx={{ flex: 1, fontWeight: 700 }}>
            Source
          </Typography>
          <IconButton size="small" onClick={onClose} aria-label="Close source drawer">
            <Icon icon="material-symbols:close-rounded" width={20} />
          </IconButton>
        </Stack>

        {data ? (
          <Stack spacing={2} sx={{ p: 2.25, overflowY: "auto", flex: 1 }}>
            <Stack spacing={0.75}>
              <Chip label={kindLabel[data.kind]} size="small" sx={{ alignSelf: "flex-start" }} />
              <Typography variant="h6" sx={{ fontWeight: 700 }}>
                {data.title}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                via {data.via}
              </Typography>
            </Stack>

            <Box
              sx={{
                borderLeft: "3px solid var(--color-secondary)",
                pl: 1.75,
                py: 0.75,
                fontStyle: "italic",
                color: "var(--color-text2)",
              }}
            >
              <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>
                {data.excerpt}
              </Typography>
            </Box>

            <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
              <Icon
                icon={data.accessOk ? "material-symbols:verified-outline-rounded" : "material-symbols:lock-outline-rounded"}
                width={16}
              />
              <Typography variant="caption" color="text.secondary">
                {data.accessOk ? "You have read access" : "Restricted — ask the owner"}
              </Typography>
            </Stack>

            <Typography variant="caption" color="text.secondary">
              Retrieved {new Date(data.retrievedAt).toLocaleString()}
            </Typography>

            {data.deepLinkUrl && /^https?:\/\//i.test(data.deepLinkUrl) ? (
              <Button
                variant="outlined"
                startIcon={<Icon icon="material-symbols:open-in-new-rounded" width={16} />}
                href={data.deepLinkUrl}
                target="_blank"
                rel="noreferrer"
              >
                Open source
              </Button>
            ) : null}
          </Stack>
        ) : (
          <Stack spacing={1} sx={{ p: 2.25 }}>
            <Typography variant="body2" color="text.secondary">
              Loading source…
            </Typography>
          </Stack>
        )}
      </Box>
    </Drawer>
  );
};

export default SourceDrawer;
