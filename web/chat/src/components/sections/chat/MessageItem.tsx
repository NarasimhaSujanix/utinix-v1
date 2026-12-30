import { Icon } from "@iconify/react";
import { Box, Button, IconButton, Stack, Tooltip, Typography } from "@mui/material";
import { useState } from "react";
import useSWR from "swr";
import BlockRenderer from "components/blocks/BlockRenderer";
import { PLAIN_REF, renderWithCites } from "components/blocks/renderWithCites";
import type { Message } from "components/blocks/types";
import { useChat } from "providers/ChatProvider";
import type { Model } from "services/api/types";
import FollowupsRow from "./FollowupsRow";
import { modelName, offeredModels } from "./modelChoice";
import MessageSteps from "./MessageSteps";
import { refusalCopy } from "./refusalCopy";
import UtinixMark from "./UtinixMark";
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

const TYPE_TONE: Record<string, [string, string]> = {
  PDF: ["var(--color-primary-l)", "var(--color-primary-t)"],
  XLS: ["var(--color-ok-l)", "var(--color-ok-t)"],
  CSV: ["var(--color-ok-l)", "var(--color-ok-t)"],
  DOC: ["var(--color-secondary-l)", "var(--color-secondary-t)"],
  SP: ["var(--color-secondary-l)", "var(--color-secondary-t)"],
  SQL: ["var(--color-warn-l)", "var(--color-warn-t)"],
};

const FileTypeBox = ({ type, size }: { type: string; size: number }): JSX.Element => {
  const tone = TYPE_TONE[type] ?? ["var(--color-bg3)", "var(--color-text2)"];
  return (
    <Box
      sx={{ width: size, height: size, borderRadius: "10px", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 11.5, fontWeight: 700, flex: "none", bgcolor: tone[0], color: tone[1] }}
    >
      {type}
    </Box>
  );
};

const formatSize = (bytes: number): string =>
  bytes >= 1_048_576 ? `${(bytes / 1_048_576).toFixed(1)} MB` : `${String(Math.max(1, Math.round(bytes / 1024)))} KB`;

const copy = (text: string): void => {
  void navigator.clipboard.writeText(text).catch(() => {
    /* clipboard can be denied in insecure contexts; nothing else to do */
  });
};

// The block types a grounded answer is written in (ADR 0026 section 1).
const ANSWER_BLOCKS = new Set(["paragraph", "list", "table", "heading", "callout", "code"]);

const MessageItem = ({ message, citationsById, isLast = false }: Props): JSX.Element => {
  const { retryMessage, openFeedbackModal, editMessage, isStreaming, citationsById: sources, openSource } = useChat();
  const { data: serverModels } = useSWR<Model[]>("/models");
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
      <Stack spacing="8px" sx={{ alignItems: "flex-end", alignSelf: "flex-end", maxWidth: "82%", width: editing !== null ? "82%" : undefined, "&:hover .umact, & .umact:focus-within": { opacity: 1 } }}>
        {(message.files ?? []).map((f) => (
          <Box
            key={f.fileId}
            sx={{ display: "flex", alignItems: "center", gap: "8px", p: "6px 8px 6px 6px", borderRadius: "10px", border: "1px solid var(--color-line)", bgcolor: "var(--color-bg)", fontSize: 13, maxWidth: 260 }}
          >
            <FileTypeBox type={f.kind} size={30} />
            <Box sx={{ minWidth: 0 }}>
              <Box component="span" sx={{ display: "block", fontWeight: 700, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {f.name}
              </Box>
              <Box component="span" sx={{ fontSize: 12, color: "var(--color-text2)" }}>
                {formatSize(f.size)}
              </Box>
            </Box>
          </Box>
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
            <Stack direction="row" spacing={0.25} className="umact" sx={{ opacity: 0, transition: "opacity .12s" }}>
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
  // This answer's own citations: sources keyed "<message id>#<ref>" for live/reopened chats,
  // plus message.citations for the reference seed data.
  const prefix = `${message.id}#`;
  const ownRefs: Record<number, string> = {};
  for (const id of Object.keys(sources)) {
    const n = Number(id.slice(prefix.length));
    if (id.startsWith(prefix) && Number.isInteger(n)) ownRefs[n] = id;
  }
  const hasOwnRefs = Object.keys(ownRefs).length > 0 || Object.keys(message.citations ?? {}).length > 0;
  const ctx = {
    messageId: message.id,
    citationsById: { ...citationsById, ...ownRefs, ...(message.citations ?? {}) },
  };
  const followupBlocks = (message.blocks ?? []).some((b) => b.type === "followups");
  // ADR 0026: when Weave sends the answer as blocks, its text.delta is only the fallback the
  // chat store keeps, so the blocks replace it; sources follow the answer, chips come last.
  const blocks = message.blocks ?? [];
  const bodyBlocks = blocks.filter((b) => b.type !== "followups");
  const chipBlocks = blocks.filter((b) => b.type === "followups");
  const answeredAsBlocks = bodyBlocks.some((b) => ANSWER_BLOCKS.has(b.type));
  return (
    <Stack direction="row" spacing="14px" sx={{ alignItems: "flex-start" }}>
      <UtinixMark size={30} />
      <Stack sx={{ flex: 1, minWidth: 0 }} spacing="14px">
        {message.styleName ? (
          <Box
            component="span"
            sx={{ alignSelf: "flex-start", display: "inline-flex", alignItems: "center", gap: "4px", fontSize: 12, fontWeight: 500, px: "9px", py: "2px", borderRadius: "99px", bgcolor: "var(--color-secondary-l)", color: "var(--color-secondary-t)" }}
          >
            <Icon icon="material-symbols:text-fields-rounded" width={12} />
            {message.styleName}
          </Box>
        ) : null}
        {message.research_ ? <ResearchCard message={message} /> : null}
        <MessageSteps message={message} />
        {message.text && !answeredAsBlocks ? (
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
        {bodyBlocks.map((b, i) => (
          <BlockRenderer key={`${message.id}-${String(i)}`} block={b} ctx={ctx} index={i} />
        ))}
        {hasOwnRefs && !streaming ? <SourcesRow refs={ownRefs} sources={sources} onOpen={openSource} /> : null}
        {chipBlocks.map((b, i) => (
          <BlockRenderer key={`${message.id}-chips-${String(i)}`} block={b} ctx={ctx} index={bodyBlocks.length + i} />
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
              <Typography variant="caption" sx={{ ml: 1, fontSize: 12, color: "var(--color-text3)" }}>
                {modelName(offeredModels(serverModels), message.modelId)}
              </Typography>
            ) : null}
          </Stack>
        ) : null}
        {!streaming && isLast && !followupBlocks && (message.followups ?? []).length > 0 ? (
          <FollowupsRow items={message.followups ?? []} />
        ) : null}
      </Stack>
    </Stack>
  );
};

export default MessageItem;
