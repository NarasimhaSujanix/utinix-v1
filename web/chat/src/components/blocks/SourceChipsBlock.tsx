import { Icon } from "@iconify/react";
import { Chip, Stack } from "@mui/material";
import useSWR from "swr";
import { useChat } from "providers/ChatProvider";
import type { Source } from "services/api/types";
import type { SourceChipsBlockData } from "./types";

const SourceChip = ({ id }: { id: string }): JSX.Element => {
  const { openSource, citationsById: known } = useChat();
  const local = known[id];
  const { data: fetched } = useSWR<Source>(local ? null : `/sources/${id}`);
  const data = local ?? fetched;
  return (
    <Chip
      size="small"
      icon={<Icon icon="material-symbols:menu-book-outline-rounded" width={14} />}
      label={data?.title ?? id}
      onClick={() => {
        openSource(id);
      }}
      sx={{
        background: "var(--color-bg2)",
        color: "var(--color-text2)",
        fontSize: 12.5,
        borderRadius: 99,
        maxWidth: 260,
        "&:hover": { background: "var(--color-bg3)", color: "var(--color-text)" },
      }}
    />
  );
};

const SourceChipsBlock = ({ block }: { block: SourceChipsBlockData }): JSX.Element => (
  <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: "wrap" }}>
    {block.ids.map((id) => (
      <SourceChip key={id} id={id} />
    ))}
  </Stack>
);

export default SourceChipsBlock;

