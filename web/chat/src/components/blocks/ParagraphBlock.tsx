import { Typography } from "@mui/material";
import { renderWithCites } from "./renderWithCites";
import type { BlockCtx, ParagraphBlockData } from "./types";

interface Props {
  block: ParagraphBlockData;
  ctx: BlockCtx;
}

const ParagraphBlock = ({ block, ctx }: Props): JSX.Element => (
  <Typography component="p" sx={{ m: 0, lineHeight: 1.65, color: "var(--color-text)" }}>
    {renderWithCites(block.text, ctx)}
  </Typography>
);

export default ParagraphBlock;
