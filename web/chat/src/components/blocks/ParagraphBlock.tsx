import { Typography } from "@mui/material";
import Inline from "./Inline";
import type { BlockCtx, ParagraphBlockData } from "./types";

interface Props {
  block: ParagraphBlockData;
  ctx: BlockCtx;
}

const ParagraphBlock = ({ block, ctx }: Props): JSX.Element => (
  <Typography component="p" sx={{ m: 0, lineHeight: 1.65, color: "var(--color-text)", whiteSpace: "pre-line" }}>
    <Inline text={block.text} ctx={ctx} />
  </Typography>
);

export default ParagraphBlock;
