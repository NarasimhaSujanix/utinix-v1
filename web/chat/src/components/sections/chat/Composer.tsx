import { Icon } from "@iconify/react";
import { Box, Chip, IconButton, Stack, Tooltip } from "@mui/material";
import { useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";
import { useChat } from "providers/ChatProvider";
import { useSettings } from "providers/SettingsProvider";
import AssistantPicker from "./AssistantPicker";
import AttachMenu from "./AttachMenu";
import ModelDropdown from "./ModelDropdown";
import PromptsPalette from "./PromptsPalette";
import ToolsMenu from "./ToolsMenu";

interface Props {
  placeholder?: string;
  onSend?: (text: string) => void;
}

const MIN_HEIGHT = 52;
const MAX_HEIGHT = 260;

const Composer = ({ placeholder = "Ask Utinix", onSend }: Props): JSX.Element => {
  const { config } = useSettings();
  const chat = useChat();
  const [text, setText] = useState("");
  const [attachAnchor, setAttachAnchor] = useState<HTMLElement | null>(null);
  const [toolsAnchor, setToolsAnchor] = useState<HTMLElement | null>(null);
  const [promptsAnchor, setPromptsAnchor] = useState<HTMLElement | null>(null);
  const ta = useRef<HTMLTextAreaElement | null>(null);

  const autoGrow = (el: HTMLTextAreaElement): void => {
    el.style.height = "auto";
    const next = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, el.scrollHeight));
    el.style.height = `${String(next)}px`;
  };

  const handleChange = (e: ChangeEvent<HTMLTextAreaElement>): void => {
    setText(e.target.value);
    autoGrow(e.target);
    if (e.target.value === "/" && ta.current) {
      setPromptsAnchor(ta.current);
    }
  };

  const doSend = (): void => {
    const t = text.trim();
    if (!t || chat.isStreaming) return;
    setText("");
    if (ta.current) ta.current.style.height = `${String(MIN_HEIGHT)}px`;
    if (onSend) onSend(t);
    else chat.sendMessage(t);
  };

  const handleKey = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (e.key === "Enter" && !e.shiftKey && config.enterToSend) {
      e.preventDefault();
      doSend();
    }
  };

  return (
    <Box
      sx={{
        background: "var(--color-surface)",
        border: "1px solid var(--color-line)",
        borderRadius: 3,
        boxShadow: "var(--shadow-2)",
        p: 1.5,
      }}
    >
      {chat.attachments.length > 0 ? (
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: "wrap", pb: 1 }}>
          {chat.attachments.map((f) => (
            <Chip
              key={f.fileId}
              size="small"
              icon={<Icon icon="material-symbols:attach-file-rounded" width={14} />}
              label={f.name}
              onDelete={() => { chat.removeAttachment(f.fileId); }}
              sx={{ maxWidth: 260 }}
            />
          ))}
        </Stack>
      ) : null}

      <textarea
        ref={ta}
        value={text}
        placeholder={placeholder}
        onChange={handleChange}
        onKeyDown={handleKey}
        aria-label="Message composer"
        style={{
          width: "100%",
          border: 0,
          resize: "none",
          outline: "none",
          background: "transparent",
          fontSize: 16,
          lineHeight: 1.5,
          minHeight: MIN_HEIGHT,
          maxHeight: MAX_HEIGHT,
          padding: "4px 6px",
          fontFamily: "inherit",
          color: "var(--color-text)",
        }}
      />

      <Stack direction="row" spacing={0.5} sx={{ alignItems: "center", mt: 0.5, flexWrap: "wrap" }}>
        <Tooltip title="Attach">
          <IconButton size="small" onClick={(e) => { setAttachAnchor(e.currentTarget); }} aria-label="Attach">
            <Icon icon="material-symbols:add-rounded" width={20} />
          </IconButton>
        </Tooltip>
        <Tooltip title="Tools">
          <IconButton size="small" onClick={(e) => { setToolsAnchor(e.currentTarget); }} aria-label="Tools">
            <Icon icon="material-symbols:tune-rounded" width={20} />
          </IconButton>
        </Tooltip>
        <AssistantPicker />
        {chat.research ? (
          <Chip size="small" label="Research" sx={{ background: "var(--color-primary-l)", color: "var(--color-primary-t)" }} />
        ) : null}
        {chat.connectors.length > 0 ? (
          <Chip size="small" label={`${String(chat.connectors.length)} connectors`} />
        ) : null}
        <Box sx={{ flex: 1 }} />
        <ModelDropdown />
        <IconButton
          onClick={chat.isStreaming ? chat.stopMessage : doSend}
          disabled={!chat.isStreaming && text.trim().length === 0}
          aria-label={chat.isStreaming ? "Stop" : "Send"}
          sx={{
            width: 40,
            height: 40,
            borderRadius: 2,
            background: chat.isStreaming ? "var(--color-text)" : "var(--color-primary)",
            color: "var(--color-on-primary)",
            "&:hover": { background: chat.isStreaming ? "var(--color-text)" : "var(--color-primary-d)" },
            "&.Mui-disabled": { background: "var(--color-line2)", color: "var(--color-text3)" },
          }}
        >
          <Icon
            icon={chat.isStreaming ? "material-symbols:stop-rounded" : "material-symbols:arrow-upward-rounded"}
            width={20}
          />
        </IconButton>
      </Stack>

      <AttachMenu
        anchor={attachAnchor}
        open={Boolean(attachAnchor)}
        onClose={() => { setAttachAnchor(null); }}
        onFiles={(files) => { chat.attachLocalFiles(files); }}
      />
      <ToolsMenu anchor={toolsAnchor} open={Boolean(toolsAnchor)} onClose={() => { setToolsAnchor(null); }} />
      <PromptsPalette
        anchor={promptsAnchor}
        open={Boolean(promptsAnchor)}
        onClose={() => { setPromptsAnchor(null); }}
        onInsert={(body) => {
          setText((prev) => (prev === "/" ? body : prev + body));
          if (ta.current) autoGrow(ta.current);
        }}
      />
    </Box>
  );
};

export default Composer;
