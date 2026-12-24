import { Box, ButtonBase } from "@mui/material";
import { useChat } from "providers/ChatProvider";

interface Props {
  items: string[];
}

const FollowupsRow = ({ items }: Props): JSX.Element => {
  const { sendMessage } = useChat();
  return (
    <Box sx={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      {items.map((it, i) => (
        <ButtonBase
          key={i}
          onClick={() => {
            sendMessage(it);
          }}
          sx={{
            height: 30,
            px: "12px",
            borderRadius: "18px",
            border: "1px solid var(--color-line)",
            bgcolor: "var(--color-bg)",
            color: "var(--color-text)",
            fontSize: 13,
            fontFamily: "inherit",
            whiteSpace: "nowrap",
            "&:hover": { bgcolor: "var(--color-bg2)" },
          }}
        >
          {it}
        </ButtonBase>
      ))}
    </Box>
  );
};

export default FollowupsRow;
