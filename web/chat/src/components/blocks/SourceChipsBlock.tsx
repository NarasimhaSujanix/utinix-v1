import { Box, ButtonBase } from "@mui/material";
import useSWR from "swr";
import { useChat } from "providers/ChatProvider";
import type { Source } from "services/api/types";
import type { SourceChipsBlockData } from "./types";

const SourceChip = ({ id, n }: { id: string; n: number }): JSX.Element => {
  const { openSource, citationsById: known } = useChat();
  const local = known[id];
  const { data: fetched } = useSWR<Source>(local ? null : `/sources/${id}`);
  const data = local ?? fetched;
  return (
    <ButtonBase
      onClick={() => {
        openSource(id);
      }}
      sx={{
        display: "inline-flex",
        alignItems: "center",
        gap: "6px",
        fontSize: 12.5,
        fontFamily: "inherit",
        p: "4px 10px",
        borderRadius: "99px",
        bgcolor: "var(--color-bg2)",
        color: "var(--color-text2)",
        "&:hover": { bgcolor: "var(--color-bg3)", color: "var(--color-text)" },
      }}
    >
      <b>{n}</b>
      {data?.title ?? id}
    </ButtonBase>
  );
};

const SourceChipsBlock = ({ block }: { block: SourceChipsBlockData }): JSX.Element => (
  <Box sx={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
    {block.ids.map((id, i) => (
      <SourceChip key={id} id={id} n={i + 1} />
    ))}
  </Box>
);

export default SourceChipsBlock;
