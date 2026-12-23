import { Icon } from "@iconify/react";
import { Box, ButtonBase } from "@mui/material";
import useSWR from "swr";
import { typeIcon } from "components/sections/artifacts/ArtifactCard";
import { useChat } from "providers/ChatProvider";
import type { Artifact } from "services/api/types";
import type { ArtBlockData } from "./types";

const ArtBlock = ({ block }: { block: ArtBlockData }): JSX.Element => {
  const { openArtifact, openArtifactId } = useChat();
  const { data } = useSWR<Artifact>(`/artifacts/${block.artifactId}`);
  const open = openArtifactId === block.artifactId;
  return (
    <ButtonBase
      onClick={() => {
        openArtifact(block.artifactId);
      }}
      sx={{
        display: "flex",
        justifyContent: "flex-start",
        alignItems: "center",
        gap: "14px",
        p: "12px 14px",
        borderRadius: "12px",
        border: open ? "1.5px solid var(--color-primary)" : "1px solid var(--color-line2)",
        bgcolor: "var(--color-surface)",
        color: "var(--color-text)",
        maxWidth: 480,
        width: "100%",
        textAlign: "left",
        fontFamily: "inherit",
        "&:hover": { borderColor: "var(--color-primary)" },
      }}
    >
      <Box sx={{ width: 40, height: 40, borderRadius: "10px", bgcolor: "var(--color-primary-l)", color: "var(--color-primary-t)", display: "flex", alignItems: "center", justifyContent: "center", flex: "none" }}>
        <Icon icon={data ? typeIcon[data.type] : "material-symbols:article-outline-rounded"} width={20} />
      </Box>
      <Box sx={{ flex: 1, minWidth: 0, lineHeight: 1.35 }}>
        <Box component="b" sx={{ display: "block", fontSize: 13, fontWeight: 700 }}>
          {data?.title ?? "Artifact"}
        </Box>
        <Box component="span" sx={{ fontSize: 12, color: "var(--color-text2)" }}>
          {data ? `${data.type} · v${String(data.versions ?? 1)} · ` : ""}Click to open
        </Box>
      </Box>
      <Icon icon="material-symbols:chevron-right-rounded" width={18} />
    </ButtonBase>
  );
};

export default ArtBlock;
