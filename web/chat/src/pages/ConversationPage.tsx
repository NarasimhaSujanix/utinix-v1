import { Icon } from "@iconify/react";
import { Box, Button, CircularProgress, IconButton, Stack, Tooltip, Typography } from "@mui/material";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import useSWR from "swr";
import ArtifactPanel from "components/sections/chat/ArtifactPanel";
import ChatRowMenu from "components/sections/chat/ChatRowMenu";
import Composer from "components/sections/chat/Composer";
import FeedbackModal from "components/sections/chat/FeedbackModal";
import MessageList from "components/sections/chat/MessageList";
import MoveToProjectDialog from "components/sections/chat/MoveToProjectDialog";
import RenameChatDialog from "components/sections/chat/RenameChatDialog";
import ShareChatDialog from "components/sections/chat/ShareChatDialog";
import SourceDrawer from "components/sections/chat/SourceDrawer";
import { retryLastId, useChat } from "providers/ChatProvider";
import { paths } from "routes/paths";
import { chatsApi, archive, remove, share } from "services/api/chats";
import type { Message } from "components/blocks/types";

interface ChatPayload {
  id: string;
  title: string;
  starred?: boolean;
  projectId?: string | null;
  messages: Message[];
  citations?: Record<number, string>;
}

const ConversationPage = (): JSX.Element => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { data, mutate } = useSWR<ChatPayload>(id ? `/chats/${id}` : null);
  const chat = useChat();
  const { loadChat } = chat;
  const [renameOpen, setRenameOpen] = useState(false);
  const [moveOpen, setMoveOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [starOverride, setStarOverride] = useState<{ id: string; value: boolean } | null>(null);

  useEffect(() => {
    if (id) loadChat(id, data);
  }, [id, data, loadChat]);

  if (!id) return <Box sx={{ p: 4 }}>No chat.</Box>;

  const ready = chat.chatId === id && chat.ready;
  const title = data?.title ?? "New chat";
  const starred = (starOverride?.id === id ? starOverride.value : undefined) ?? data?.starred ?? false;

  // The last turn, a failed prompt included; never an earlier answer (#377).
  const retryLast = (): void => {
    const last = retryLastId(chat.messages);
    if (last) chat.retryMessage(last);
  };

  const toggleStar = (): void => {
    const next = !starred;
    setStarOverride({ id, value: next });
    void chatsApi.patch(id, { starred: next });
  };

  return (
    <Box sx={{ display: "flex", height: "calc(100dvh - 72px)", minHeight: 0, width: "100%", overflow: "hidden" }}>
      <Stack sx={{ flex: 1, minWidth: 0, height: "100%" }}>
        <Stack
          direction="row"
          spacing={1}
          sx={{ alignItems: "center", px: 3, height: 52, flexShrink: 0, borderBottom: "1px solid var(--color-line)" }}
        >
          <Typography
            component="h1"
            sx={{ fontSize: 15, fontWeight: 700, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0 }}
          >
            {title}
          </Typography>
          <Tooltip title="Rename">
            <IconButton
              size="small"
              onClick={() => {
                setRenameOpen(true);
              }}
              aria-label="Rename chat"
            >
              <Icon icon="material-symbols:edit-outline-rounded" width={16} />
            </IconButton>
          </Tooltip>
          <Box sx={{ flex: 1 }} />
          <Tooltip title={starred ? "Unstar chat" : "Star chat"}>
            <IconButton size="small" onClick={toggleStar} aria-label={starred ? "Unstar chat" : "Star chat"} aria-pressed={starred}>
              <Icon
                icon={starred ? "material-symbols:star-rounded" : "material-symbols:star-outline-rounded"}
                width={18}
                style={starred ? { color: "var(--color-secondary)" } : undefined}
              />
            </IconButton>
          </Tooltip>
          <Button
            size="small"
            variant="outlined"
            startIcon={<Icon icon="material-symbols:share-outline-rounded" width={16} />}
            onClick={() => {
              setShareOpen(true);
            }}
          >
            Share
          </Button>
          <ChatRowMenu
            starred={starred}
            onStar={toggleStar}
            onRename={() => {
              setRenameOpen(true);
            }}
            onMove={() => {
              setMoveOpen(true);
            }}
            onShare={() => {
              setShareOpen(true);
            }}
            onExport={() => {
              window.open(`/api/v1/chats/${id}:export?fmt=md`, "_blank");
            }}
            onArchive={() => {
              void archive(id).then(() => navigate(paths.chats));
            }}
            onDelete={() => {
              void remove(id).then(() => navigate(paths.chats));
            }}
          />
        </Stack>

        {ready ? (
          <MessageList
            messages={chat.messages}
            citationsById={chat.citationRefs}
            error={chat.error}
            onRetry={retryLast}
            onDismissError={chat.dismissError}
            fileNotice={chat.fileNotice}
            onDismissFileNotice={chat.dismissFileNotice}
          />
        ) : (
          <Stack sx={{ alignItems: "center", justifyContent: "center", flex: 1 }}>
            <CircularProgress size={24} />
          </Stack>
        )}
        <Box sx={{ px: 3, pb: 2.25, pt: 1.25, flexShrink: 0 }}>
          <Box sx={{ maxWidth: 820, mx: "auto" }}>
            <Composer placeholder="Reply to Utinix AI…" />
            <Typography variant="caption" color="text.secondary" sx={{ display: "block", textAlign: "center", mt: 1 }}>
              Responses can be wrong. Check important figures.
            </Typography>
          </Box>
        </Box>
      </Stack>

      {chat.openArtifactId ? <ArtifactPanel artifactId={chat.openArtifactId} /> : null}
      <SourceDrawer openId={chat.openSourceId} onClose={chat.closeSource} />
      <FeedbackModal />

      <RenameChatDialog
        open={renameOpen}
        initial={title}
        onClose={() => {
          setRenameOpen(false);
        }}
        onSubmit={(next) => {
          void chatsApi.rename(id, next).then(() => mutate());
        }}
      />
      <MoveToProjectDialog
        open={moveOpen}
        onClose={() => {
          setMoveOpen(false);
        }}
        onPick={(projectId) => {
          void chatsApi.patch(id, { projectId }).then(() => mutate());
        }}
      />
      <ShareChatDialog
        open={shareOpen}
        onClose={() => {
          setShareOpen(false);
        }}
        onShare={async (scope, invitees) => {
          const res = await share(id, { scope, invitees: invitees.map((n) => ({ id: n, name: n })) });
          return res.url ?? "";
        }}
      />
    </Box>
  );
};

export default ConversationPage;
