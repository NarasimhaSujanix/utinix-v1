import { Icon } from "@iconify/react";
import { Box, Button, Chip, IconButton, Stack, Tooltip } from "@mui/material";
import { useState } from "react";
import { useChat } from "providers/ChatProvider";
import type { CodeBlockData } from "./types";

const CodeBlock = ({ block }: { block: CodeBlockData }): JSX.Element => {
  const { openArtifact } = useChat();
  const [copied, setCopied] = useState(false);
  const code = block.code ?? "";
  const copy = async (): Promise<void> => {
    try {
      await navigator.clipboard.writeText(code);
    } catch {
      // Clipboard can be denied (insecure context, iframe, user choice); still show feedback.
    }
    setCopied(true);
    window.setTimeout(() => { setCopied(false); }, 1500);
  };
  return (
    <Box sx={{ borderRadius: 2, overflow: "hidden", background: "var(--color-code-bg)" }}>
      <Stack
        direction="row"
        spacing={1}
        sx={{ alignItems: "center", px: 1.5, py: 0.5, color: "#C9C6C6", background: "rgba(255,255,255,0.06)", fontSize: 12 }}
      >
        <Chip
          label={block.lang || "text"}
          size="small"
          sx={{ height: 22, background: "rgba(255,255,255,0.08)", color: "#E7E5E5", fontSize: 11 }}
        />
        <Box sx={{ flex: 1 }} />
        {block.artifactId ? (
          <Button
            size="small"
            variant="text"
            onClick={() => {
              if (block.artifactId) openArtifact(block.artifactId);
            }}
            sx={{ color: "#E7E5E5" }}
            startIcon={<Icon icon="material-symbols:open-in-new-rounded" width={14} />}
          >
            Open artifact
          </Button>
        ) : null}
        <Tooltip title={copied ? "Copied" : "Copy"}>
          <IconButton size="small" onClick={() => void copy()} sx={{ color: "#E7E5E5" }} aria-label="Copy code">
            <Icon icon={copied ? "material-symbols:check-rounded" : "material-symbols:content-copy-outline-rounded"} width={16} />
          </IconButton>
        </Tooltip>
      </Stack>
      <Box
        component="pre"
        sx={{
          m: 0,
          p: 2,
          color: "var(--color-code-t)",
          fontSize: 13,
          lineHeight: 1.6,
          overflowX: "auto",
          fontFamily: "var(--font-mono, ui-monospace)",
        }}
      >
        {code}
      </Box>
    </Box>
  );
};

export default CodeBlock;
