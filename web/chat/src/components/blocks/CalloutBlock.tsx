import { Icon } from "@iconify/react";
import { Box, Stack, Typography } from "@mui/material";
import Inline from "./Inline";
import type { BlockCtx, CalloutBlockData } from "./types";

const palette: Record<CalloutBlockData["tone"], { bg: string; fg: string; icon: string }> = {
  info: { bg: "var(--color-secondary-l)", fg: "var(--color-secondary-t)", icon: "material-symbols:info-outline-rounded" },
  warn: { bg: "var(--color-warn-l)", fg: "var(--color-warn-t)", icon: "material-symbols:warning-outline-rounded" },
  success: { bg: "var(--color-ok-l)", fg: "var(--color-ok-t)", icon: "material-symbols:check-circle-outline-rounded" },
};

const CalloutBlock = ({ block, ctx }: { block: CalloutBlockData; ctx?: BlockCtx }): JSX.Element => {
  const p = palette[block.tone];
  return (
    <Box
      sx={{
        borderRadius: 2,
        p: 1.5,
        background: p.bg,
        color: p.fg,
      }}
    >
      <Stack direction="row" spacing={1.25} sx={{ alignItems: "flex-start" }}>
        <Icon icon={p.icon} width={20} />
        <Typography variant="body2"><Inline text={block.text} ctx={ctx} /></Typography>
      </Stack>
    </Box>
  );
};

export default CalloutBlock;
