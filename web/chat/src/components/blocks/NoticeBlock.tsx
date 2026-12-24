import { Icon } from "@iconify/react";
import { Box, Stack, Typography } from "@mui/material";
import Inline from "./Inline";
import type { BlockCtx, NoticeBlockData } from "./types";

const palette: Record<NoticeBlockData["kind"], { bg: string; fg: string; icon: string; label: string }> = {
  guard: { bg: "var(--color-secondary-l)", fg: "var(--color-secondary-t)", icon: "material-symbols:shield-outline-rounded", label: "Guard" },
  error: { bg: "var(--color-err-l)", fg: "var(--color-err-t)", icon: "material-symbols:error-outline-rounded", label: "Error" },
  memory: { bg: "var(--color-primary-l)", fg: "var(--color-primary-t)", icon: "material-symbols:memory-outline-rounded", label: "Remembered" },
  notfound: { bg: "var(--color-bg2)", fg: "var(--color-text2)", icon: "material-symbols:search-off-rounded", label: "Not found" },
  info: { bg: "var(--color-bg2)", fg: "var(--color-text2)", icon: "material-symbols:info-outline-rounded", label: "Info" },
};

const NoticeBlock = ({ block, ctx }: { block: NoticeBlockData; ctx?: BlockCtx }): JSX.Element => {
  const p = palette[block.kind];
  return (
    <Box sx={{ borderRadius: 2, p: 1.5, background: p.bg, color: p.fg }}>
      <Stack direction="row" spacing={1.25} sx={{ alignItems: "flex-start" }}>
        <Icon icon={p.icon} width={20} />
        <Stack spacing={0.25}>
          <Typography variant="caption" sx={{ fontWeight: 700 }}>
            {p.label}
          </Typography>
          <Typography variant="body2"><Inline text={block.text} ctx={ctx} /></Typography>
        </Stack>
      </Stack>
    </Box>
  );
};

export default NoticeBlock;
