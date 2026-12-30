import { Alert, Box, Button, CircularProgress, IconButton, Stack, Typography } from "@mui/material";
import { Icon } from "@iconify/react";
import { useEffect, useMemo, useRef } from "react";
import type { Message } from "components/blocks/types";
import type { FileNotice } from "providers/readChatFiles";
import MessageItem from "./MessageItem";

interface Props {
  messages: Message[];
  citationsById: Record<number, string>;
  error?: { code: string; retryAfterS?: number } | null;
  onRetry?: () => void;
  onDismissError?: () => void;
  fileNotice?: FileNotice | null;
  onDismissFileNotice?: () => void;
}

const MessageList = ({
  messages,
  citationsById,
  error,
  onRetry,
  onDismissError,
  fileNotice,
  onDismissFileNotice,
}: Props): JSX.Element => {
  const scrollerRef = useRef<HTMLDivElement | null>(null);
  const lastKey = useMemo(() => {
    const last = messages[messages.length - 1];
    if (!last) return "";
    return `${last.id}-${String(messages.length)}-${String(last.blocks?.length ?? 0)}-${String((last.text ?? "").length)}`;
  }, [messages]);

  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight });
  }, [lastKey]);

  return (
    <Box ref={scrollerRef} sx={{ flex: 1, overflowY: "auto", px: 3, py: 3.5 }}>
      <Stack spacing={3.25} sx={{ maxWidth: 820, mx: "auto" }}>
        {messages.map((m, i) => (
          <MessageItem key={m.id} message={m} citationsById={citationsById} isLast={i === messages.length - 1} />
        ))}
        {/* Always mounted, so screen readers announce what is put in it. */}
        <Box role="status" aria-live="polite" data-testid="file-notice">
          {fileNotice ? (
            <Stack
              direction="row"
              spacing={1}
              sx={{
                alignItems: "center",
                px: 1.5,
                py: 1,
                borderRadius: 1,
                bgcolor: fileNotice.busy ? "var(--color-bg)" : "var(--color-warn-l)",
                color: fileNotice.busy ? "var(--color-text)" : "var(--color-warn-t)",
              }}
            >
              {fileNotice.busy ? (
                <CircularProgress size={14} aria-hidden />
              ) : (
                <Icon icon="material-symbols:warning-outline-rounded" width={18} aria-hidden />
              )}
              <Typography variant="body2" sx={{ flex: 1 }}>
                {fileNotice.text}
              </Typography>
              {!fileNotice.busy && onDismissFileNotice ? (
                <IconButton size="small" aria-label="Dismiss file notice" onClick={onDismissFileNotice}>
                  <Icon icon="material-symbols:close-rounded" width={16} aria-hidden />
                </IconButton>
              ) : null}
            </Stack>
          ) : null}
        </Box>
        {error ? (
          <Alert
            severity="error"
            onClose={onDismissError}
            action={
              onRetry ? (
                <Button color="inherit" size="small" onClick={onRetry}>
                  Retry
                </Button>
              ) : undefined
            }
          >
            The reply could not be completed ({error.code}
            {error.retryAfterS !== undefined ? `, retry in ${String(error.retryAfterS)}s` : ""}).
          </Alert>
        ) : null}
      </Stack>
    </Box>
  );
};

export default MessageList;
