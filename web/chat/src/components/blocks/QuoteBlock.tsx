import { Box, Typography } from "@mui/material";
import SourceText from "./SourceText";
import type { QuoteBlockData } from "./types";

const QuoteBlock = ({ block }: { block: QuoteBlockData }): JSX.Element => (
  <Box
    sx={{
      borderLeft: "3px solid var(--color-secondary)",
      pl: 1.75,
      py: 0.75,
      color: "var(--color-text2)",
    }}
  >
    <Box sx={{ fontStyle: "italic" }}>
      <SourceText text={block.text} />
    </Box>
    <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: "block" }}>
      — {block.cite}
    </Typography>
  </Box>
);

export default QuoteBlock;
