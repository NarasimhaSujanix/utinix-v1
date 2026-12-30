import { useState } from "react";
import useSWR from "swr";
import { useSnackbar } from "notistack";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Skeleton from "@mui/material/Skeleton";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import EmptyState from "components/common/EmptyState";
import PageHeader from "components/common/PageHeader";
import StatusChip, { type StatusTone } from "components/common/StatusChip";
import { relativeTime } from "lib/relativeTime";
import {
  FILES_KEY,
  anyBusy,
  fileStatus,
  formatSize,
  restoreFile,
  trashFile,
  type FileItem,
  type FileStatus,
  type FolderListing,
} from "services/api/files";
import type { ApiError } from "services/api/types";

const STATUS: Record<FileStatus, { tone: StatusTone; label: string }> = {
  scanning: { tone: "processing", label: "Scanning" },
  reading: { tone: "review", label: "Reading" },
  ready: { tone: "ok", label: "Ready" },
  failed: { tone: "err", label: "Failed" },
};

const failedReason = (f: FileItem): string =>
  f.scan === "blocked" ? "Blocked by the virus scan" : "Could not be read into the chat";

const StatusCell = ({ f }: { f: FileItem }): JSX.Element | null => {
  if (f.kind === "folder") return null;
  const status = fileStatus(f);
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
      <StatusChip tone={STATUS[status].tone} label={STATUS[status].label} />
      {status === "failed" && (
        <Typography variant="caption" sx={{ color: "text.secondary" }}>
          {failedReason(f)}
        </Typography>
      )}
    </Box>
  );
};

const visuallyHidden = {
  position: "absolute",
  width: 1,
  height: 1,
  overflow: "hidden",
  clip: "rect(0 0 0 0)",
  whiteSpace: "nowrap",
} as const;

// The user's own files: what they uploaded in chat (with UTINIX_FILES on), each with its size and
// where it is (scanning, reading, ready or failed), and a way to remove it. Names are text only.
const FilesPage = (): JSX.Element => {
  const { enqueueSnackbar, closeSnackbar } = useSnackbar();
  const [removing, setRemoving] = useState<string | null>(null);
  const { data, error, isLoading, mutate } = useSWR<FolderListing, ApiError>(FILES_KEY, {
    // Look again while a file is still being scanned or read, then stop.
    refreshInterval: (latest) => (latest !== undefined && anyBusy(latest.items) ? 4_000 : 0),
  });
  const items = data?.items ?? [];

  const undo = async (f: FileItem): Promise<void> => {
    try {
      await restoreFile(f.id);
      enqueueSnackbar(`${f.name} is back.`, { variant: "success" });
    } catch {
      enqueueSnackbar("Could not bring it back. Try again.", { variant: "error" });
    }
    await mutate();
  };

  const remove = async (f: FileItem): Promise<void> => {
    setRemoving(f.id);
    try {
      await trashFile(f.id);
      await mutate({ ...(data ?? { path: [] }), items: items.filter((i) => i.id !== f.id) }, { revalidate: true });
      enqueueSnackbar(`Removed ${f.name}. It is deleted for good after 30 days.`, {
        variant: "info",
        action: (key) => (
          <Button
            color="inherit"
            size="small"
            onClick={() => {
              closeSnackbar(key);
              void undo(f);
            }}
          >
            Undo
          </Button>
        ),
      });
    } catch {
      enqueueSnackbar(`Could not remove ${f.name}. Try again.`, { variant: "error" });
    } finally {
      setRemoving(null);
    }
  };

  let body: JSX.Element;
  if (error?.code === "files_disabled") {
    body = (
      <EmptyState
        title="Files are switched off on this server."
        subtitle="Ask your administrator to turn on Utinix Files."
        icon="material-symbols:folder-off-outline-rounded"
      />
    );
  } else if (error !== undefined) {
    body = (
      <EmptyState
        title="Could not load your files."
        icon="material-symbols:error-outline-rounded"
        action={{ label: "Try again", onClick: () => void mutate() }}
      />
    );
  } else if (isLoading) {
    body = (
      <Box aria-busy="true" aria-label="Loading your files">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} variant="rounded" height={44} sx={{ mb: 1 }} />
        ))}
      </Box>
    );
  } else if (items.length === 0) {
    body = (
      <EmptyState
        title="No files yet."
        subtitle="Files you attach in a chat show up here."
        icon="material-symbols:draft-outline-rounded"
      />
    );
  } else {
    body = (
      <Table size="small" aria-label="Your files">
        <TableHead>
          <TableRow>
            <TableCell>Name</TableCell>
            <TableCell align="right">Size</TableCell>
            <TableCell>Status</TableCell>
            <TableCell>Added</TableCell>
            <TableCell align="right">
              <Box component="span" sx={visuallyHidden}>
                Actions
              </Box>
            </TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {items.map((f) => (
            <TableRow key={f.id} hover>
              <TableCell sx={{ maxWidth: 420 }}>
                <Box sx={{ display: "flex", alignItems: "center", gap: 1, minWidth: 0 }}>
                  <Icon
                    icon={f.kind === "folder" ? "material-symbols:folder-outline-rounded" : "material-symbols:draft-outline-rounded"}
                    width={18}
                    aria-hidden
                  />
                  <Typography variant="body2" noWrap title={f.name}>
                    {f.name}
                  </Typography>
                </Box>
              </TableCell>
              <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                {formatSize(f.size)}
              </TableCell>
              <TableCell>
                <StatusCell f={f} />
              </TableCell>
              <TableCell sx={{ whiteSpace: "nowrap", color: "text.secondary" }}>
                {relativeTime(f.createdAt)}
              </TableCell>
              <TableCell align="right">
                {f.access === "owner" && (
                  <IconButton
                    size="small"
                    aria-label={`Remove ${f.name}`}
                    disabled={removing === f.id}
                    onClick={() => void remove(f)}
                  >
                    <Icon icon="material-symbols:delete-outline-rounded" width={18} aria-hidden />
                  </IconButton>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    );
  }

  return (
    <Box sx={{ px: { xs: 2.5, md: 5 }, py: { xs: 3, md: 4 }, maxWidth: 1080, mx: "auto" }}>
      <PageHeader
        title="Files"
        description="Files you uploaded in your chats. Only you can see them. A removed file is deleted for good after 30 days."
      />
      {body}
    </Box>
  );
};

export default FilesPage;
