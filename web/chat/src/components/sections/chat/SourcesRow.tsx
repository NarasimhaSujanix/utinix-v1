import { Icon } from "@iconify/react";
import { Chip, Stack, Typography } from "@mui/material";
import type { Source } from "services/api/types";

interface Props {
  refs: Record<number, string>;
  sources: Record<string, Source>;
  onOpen: (id: string) => void;
}

/** The sources an answer cites, numbered as in its text. Each chip opens the quote. */
const SourcesRow = ({ refs, sources, onOpen }: Props): JSX.Element => {
  const numbers = Object.keys(refs).map(Number).sort((a, b) => a - b);
  return (
    <Stack spacing={0.75}>
      <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
        Sources
      </Typography>
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: "wrap" }}>
        {numbers.map((n) => {
          const id = refs[n] ?? "";
          return (
            <Chip
              key={id}
              size="small"
              icon={<Icon icon="material-symbols:menu-book-outline-rounded" width={14} />}
              label={`${String(n)}. ${sources[id]?.title ?? "Source"}`}
              onClick={() => {
                onOpen(id);
              }}
              aria-label={`Open source ${String(n)}`}
              sx={{
                background: "var(--color-bg2)",
                color: "var(--color-text2)",
                fontSize: 12.5,
                borderRadius: 99,
                maxWidth: 320,
                "&:hover": { background: "var(--color-bg3)", color: "var(--color-text)" },
              }}
            />
          );
        })}
      </Stack>
    </Stack>
  );
};

export default SourcesRow;
