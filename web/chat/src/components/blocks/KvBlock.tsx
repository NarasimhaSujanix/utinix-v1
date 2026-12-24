import { Box, Typography } from "@mui/material";
import Inline from "./Inline";
import type { BlockCtx, KvBlockData } from "./types";

const KvBlock = ({ block, ctx }: { block: KvBlockData; ctx?: BlockCtx }): JSX.Element => (
  <Box
    sx={{
      display: "grid",
      gridTemplateColumns: "150px 1fr",
      gap: "6px 14px",
      "@media (max-width: 620px)": { gridTemplateColumns: "1fr" },
    }}
  >
    {block.items.flatMap(([k, v], i) => [
      <Typography key={`k-${String(i)}`} variant="caption" color="text.secondary">
        {k}
      </Typography>,
      <Typography key={`v-${String(i)}`} variant="body2">
        <Inline text={v} ctx={ctx} />
      </Typography>,
    ])}
  </Box>
);

export default KvBlock;
