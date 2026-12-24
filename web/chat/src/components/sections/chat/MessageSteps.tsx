import { Icon } from "@iconify/react";
import { Box, CircularProgress, Collapse, Stack, Typography } from "@mui/material";
import { useState } from "react";
import Inline from "components/blocks/Inline";
import type { Message } from "components/blocks/types";

interface Props {
  message: Message;
  defaultOpen?: boolean;
}

const TONE: Record<string, [string, string]> = {
  sec: ["var(--color-secondary-l)", "var(--color-secondary-t)"],
  ok: ["var(--color-ok-l)", "var(--color-ok-t)"],
  pri: ["var(--color-primary-l)", "var(--color-primary-t)"],
  mut: ["var(--color-bg3)", "var(--color-text2)"],
};

function iconFor(tool: string): { icon: string; tone: [string, string] } {
  if (tool.includes("db")) return { icon: "material-symbols:database-outline-rounded", tone: TONE.sec as [string, string] };
  if (tool.includes("file")) return { icon: "material-symbols:description-outline-rounded", tone: TONE.ok as [string, string] };
  if (tool.includes("search")) return { icon: "material-symbols:search-rounded", tone: TONE.pri as [string, string] };
  if (tool.includes("globe")) return { icon: "material-symbols:public", tone: TONE.mut as [string, string] };
  return { icon: "material-symbols:extension-outline-rounded", tone: TONE.mut as [string, string] };
}

const MessageSteps = ({ message, defaultOpen }: Props): JSX.Element | null => {
  const streaming = message.streaming === true;
  const [openState, setOpen] = useState<boolean | null>(defaultOpen ?? null);
  const tools = message.toolCalls ?? [];
  const thinking = message.thinkingSummary ?? "";
  if (!thinking && tools.length === 0 && !streaming) return null;
  const open = openState ?? streaming;
  const busyTool = tools.find((t) => t.status === undefined);
  const waiting = streaming && !message.text;
  const label = waiting
    ? busyTool
      ? busyTool.label
      : thinking
        ? "Thinking…"
        : "Working…"
    : `${thinking ? (message.thinkingSecs !== undefined ? `Thought for ${String(message.thinkingSecs)}s` : "Thought briefly") : "Worked"}${tools.length > 0 ? ` · used ${String(tools.length)} tool${tools.length > 1 ? "s" : ""}` : ""}`;
  return (
    <Box sx={{ border: "1px solid var(--color-line)", borderRadius: "12px", background: "var(--color-surface)" }}>
      <button
        type="button"
        onClick={() => {
          setOpen(!open);
        }}
        style={{
          width: "100%",
          display: "flex",
          alignItems: "center",
          gap: 8,
          padding: "10px 14px",
          border: 0,
          background: "transparent",
          color: "var(--color-text2)",
          fontSize: 13,
          textAlign: "left",
          cursor: "pointer",
        }}
        aria-expanded={open}
      >
        {waiting ? (
          <CircularProgress size={14} thickness={5} />
        ) : (
          <Icon icon="material-symbols:lightbulb-outline-rounded" width={16} />
        )}
        <span style={{ flex: 1 }}>{label}</span>
        <Icon icon={open ? "material-symbols:expand-less-rounded" : "material-symbols:expand-more-rounded"} width={18} />
      </button>
      <Collapse in={open} unmountOnExit>
        <Stack spacing="9px" sx={{ px: "14px", py: "10px", borderTop: "1px solid var(--color-line)", fontSize: 13 }}>
          {thinking ? (
            <Typography variant="body2" sx={{ color: "var(--color-text2)", fontStyle: "italic", whiteSpace: "pre-wrap", fontSize: 13.5 }}>
              {thinking}
            </Typography>
          ) : null}
          {tools.map((t) => {
            const ic = iconFor(t.tool);
            return (
              <Stack key={t.callId} direction="row" spacing={1.25} sx={{ alignItems: "center" }}>
                <Box
                  sx={{
                    width: 24,
                    height: 24,
                    borderRadius: "6px",
                    background: ic.tone[0],
                    color: ic.tone[1],
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    flex: "none",
                  }}
                >
                  <Icon icon={ic.icon} width={14} />
                </Box>
                <Typography variant="body2" sx={{ flex: 1, fontSize: 13 }}>
                  <Inline text={t.label} />
                  {t.status === "denied" ? " · denied" : t.status === "failed" ? " · failed" : ""}
                </Typography>
                {t.status === undefined ? (
                  <CircularProgress size={12} thickness={5} />
                ) : t.detail ? (
                  <Box component="span" sx={{ fontFamily: "ui-monospace, monospace", fontSize: 12, color: "var(--color-text3)" }}>
                    {t.detail}
                  </Box>
                ) : null}
              </Stack>
            );
          })}
        </Stack>
      </Collapse>
    </Box>
  );
};

export default MessageSteps;
