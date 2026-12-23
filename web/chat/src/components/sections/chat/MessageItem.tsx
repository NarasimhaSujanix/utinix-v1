import { Icon } from "@iconify/react";
import { Box, Button, Chip, IconButton, Stack, Tooltip, Typography } from "@mui/material";
import { useState } from "react";
import BlockRenderer from "components/blocks/BlockRenderer";
import { PLAIN_REF, renderWithCites } from "components/blocks/renderWithCites";
import type { Message } from "components/blocks/types";
import AvatarBubble from "components/common/AvatarBubble";
import { useChat } from "providers/ChatProvider";
import FollowupsRow from "./FollowupsRow";
import MessageSteps from "./MessageSteps";
import { refusalCopy } from "./refusalCopy";
import ResearchCard from "./ResearchCard";
import SourcesRow from "./SourcesRow";

interface Props {
  message: Message;
  citationsById: Record<number, string>;
  isLast?: boolean;
}

const plainText = (m: Message): string => {
  const parts: string[] = [];
  if (m.text) parts.push(m.text);
  (m.blocks ?? []).forEach((b) => {
    if (b.type === "paragraph" || b.type === "callout") parts.push(b.text.replace(/\[cite ref=\d+\]/g, ""));
    else if (b.type === "list") parts.push(b.items.map((it) => `- ${it}`).join("\n"));
    else if (b.type === "heading") parts.push(b.text);
  });
  return parts.join("\n\n");
};

const copy = (text: string): void => {
  void navigator.clipboard.writeText(text).catch(() => {
    /* clipboard can be denied in insecure contexts; nothing else to do */
  });
};

const MessageItem = ({ message, citationsById, isLast = false }: Props): JSX.Element => {
  const { retryMessage, openFeedbackModal, editMessage, isStreaming, citationsById: sources, openSource } = useChat();
  const [editing, setEditing] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const doCopy = (text: string): void => {
    copy(text);
    setCopied(true);
    window.setTimeout(() => {
      setCopied(false);
    }, 1500);
  };

  if (message.role === "user") {
    return (
      <Stack spacing={0.75} sx={{ alignItems: "flex-end", alignSelf: "flex-end", maxWidth: "82%", width: editing !== null ? "82%" : undefined }}>
        {(message.files ?? []).map((f) => (
          <Chip
            key={f.fileId}
            size="small"
            icon={<Icon icon="material-symbols:attach-file-rounded" width={14} />}
            label={f.name}
          />
        ))}
        {editing !== null ? (
          <Stack spacing={1} sx={{ width: "100%" }}>
            <Box
              component="textarea"
              autoFocus
              rows={3}
              value={editing}
              onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => {
                setEditing(e.target.value);
              }}
              aria-label="Edit message"
              sx={{
                width: "100%",
                border: "1px solid var(--color-line2)",
                borderRadius: 2,
                p: 1.25,
                font: "inherit",
                resize: "vertical",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            />
            <Stack direction="row" spacing={1} sx={{ justifyContent: "flex-end" }}>
              <Button
                size="small"
                onClick={() => {
                  setEditing(null);
                }}
              >
                Cancel
              </Button>
              <Button
                size="small"
                variant="contained"
                disabled={isStreaming || editing.trim().length === 0}
                onClick={() => {
                  editMessage(message.id, editing);
                  setEditing(null);
                }}
              >
                Save and resend
              </Button>
            </Stack>
          </Stack>
        ) : (
          <>
            <Box
              sx={{
                background: "var(--color-bg2)",
                borderRadius: "16px 16px 4px 16px",
                px: 2,
                py: 1.25,
                whiteSpace: "pre-wrap",
                overflowWrap: "anywhere",
              }}
            >
              {message.text}
            </Box>
            <Stack direction="row" spacing={0.25}>
              <Tooltip title="Edit message">
                <span>
                  <IconButton
                    size="small"
                    disabled={isStreaming}
                    onClick={() => {
                      setEditing(message.text ?? "");
                    }}
                    aria-label="Edit message"
                  >
                    <Icon icon="material-symbols:edit-outline-rounded" width={16} />
                  </IconButton>
                </span>
              </Tooltip>
              <Tooltip title={copied ? "Copied" : "Copy message"}>
                <IconButton
                  size="small"
                  onClick={() => {
                    doCopy(message.text ?? "");
                  }}
                  aria-label="Copy message"
                >
                  <Icon icon="material-symbols:content-copy-outline-rounded" width={16} />
                </IconButton>
              </Tooltip>
            </Stack>
          </>
        )}
      </Stack>
    );
  }

  const streaming = message.streaming === true;
  // This answer's own citations: sources keyed "<message id>#<ref>" (live and reopened alike).
  const prefix = `${message.id}#`;
  const ownRefs: Record<number, string> = {};
  for (const id of Object.keys(sources)) {
    const n = Number(id.slice(prefix.length));
    if (id.startsWith(prefix) && Number.isInteger(n)) ownRefs[n] = id;
  }
  const hasOwnRefs = Object.keys(ownRefs).length > 0;
  const ctx = { messageId: message.id, citationsById: { ...citationsById, ...ownRefs } };
  const followupBlocks = (message.blocks ?? []).some((b) => b.type === "followups");
  return (
    <Stack direction="row" spacing={2} sx={{ alignItems: "flex-start" }}>
      <AvatarBubble name="Utinix" size={30} bg="var(--color-primary)" fg="var(--color-on-primary)" />
      <Stack sx={{ flex: 1, minWidth: 0 }} spacing={1.5}>
        {message.research_ ? <ResearchCard message={message} /> : null}
        <MessageSteps message={message} />
        {message.text ? (
          <Typography component="p" sx={{ m: 0, lineHeight: 1.65, color: "var(--color-text)", whiteSpace: "pre-wrap" }}>
            {hasOwnRefs ? renderWithCites(message.text, ctx, PLAIN_REF) : message.text}
            {streaming ? (
              <Box
                component="span"
                sx={{
                  color: "var(--color-primary)",
                  ml: 0.25,
                  animation: "utinixBlink 1s steps(2) infinite",
                  "@keyframes utinixBlink": { "50%": { opacity: 0 } },
                }}
              >
                ▍
              </Box>
            ) : null}
          </Typography>
        ) : null}
        {hasOwnRefs && !streaming ? <SourcesRow refs={ownRefs} sources={sources} onOpen={openSource} /> : null}
        {(message.blocks ?? []).map((b, i) => (
          <BlockRenderer key={`${message.id}-${String(i)}`} block={b} ctx={ctx} index={i} />
        ))}
        {message.outcome === "stopped" ? (
          <Typography variant="caption" color="text.secondary">
            Stopped generating.
          </Typography>
        ) : null}
        {message.outcome === "refused"
          ? (() => {
              const { title, hint } = refusalCopy(message.refusalType);
              return (
                <Box
                  role="status"
                  sx={{
                    borderLeft: "3px solid var(--color-line2)",
                    pl: 1.5,
                    py: 0.5,
                  }}
                >
                  <Typography variant="body2" sx={{ color: "var(--color-text)" }}>
                    {title}
                  </Typography>
                  <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.25 }}>
                    {hint}
                  </Typography>
                </Box>
              );
            })()
          : null}
        {!streaming && isLast && !followupBlocks && (message.followups ?? []).length > 0 ? (
          <FollowupsRow items={message.followups ?? []} />
        ) : null}
        {!streaming ? (
          <Stack direction="row" spacing={0.25} sx={{ color: "var(--color-text2)", alignItems: "center" }}>
            <Tooltip title={copied ? "Copied" : "Copy response"}>
              <IconButton
                size="small"
                onClick={() => {
                  doCopy(plainText(message));
                }}
                aria-label="Copy response"
              >
                <Icon icon="material-symbols:content-copy-outline-rounded" width={16} />
              </IconButton>
            </Tooltip>
            <Tooltip title="Retry">
              <span>
                <IconButton
                  size="small"
                  disabled={isStreaming}
                  onClick={() => {
                    retryMessage(message.id);
                  }}
                  aria-label="Retry"
                >
                  <Icon icon="material-symbols:refresh-rounded" width={16} />
                </IconButton>
              </span>
            </Tooltip>
            <Tooltip title="Good response">
              <IconButton
                size="small"
                onClick={() => {
                  openFeedbackModal(message.id, "up");
                }}
                sx={{ color: message.feedback === "up" ? "var(--color-primary)" : "inherit" }}
                aria-label="Good response"
                aria-pressed={message.feedback === "up"}
              >
                <Icon
                  icon={message.feedback === "up" ? "material-symbols:thumb-up-rounded" : "material-symbols:thumb-up-outline-rounded"}
                  width={16}
                />
              </IconButton>
            </Tooltip>
            <Tooltip title="Bad response">
              <IconButton
                size="small"
                onClick={() => {
                  openFeedbackModal(message.id, "down");
                }}
                sx={{ color: message.feedback === "down" ? "var(--color-primary)" : "inherit" }}
                aria-label="Bad response"
                aria-pressed={message.feedback === "down"}
              >
                <Icon
                  icon={message.feedback === "down" ? "material-symbols:thumb-down-rounded" : "material-symbols:thumb-down-outline-rounded"}
                  width={16}
                />
              </IconButton>
            </Tooltip>
            {message.modelId ? (
              <Typography variant="caption" color="text.secondary" sx={{ ml: 1, textTransform: "capitalize" }}>
                {message.modelId}
              </Typography>
            ) : null}
          </Stack>
        ) : null}
      </Stack>
    </Stack>
  );
};

export default MessageItem;
