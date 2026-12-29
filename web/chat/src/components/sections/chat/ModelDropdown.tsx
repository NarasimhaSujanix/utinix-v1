import { Icon } from "@iconify/react";
import { Button, Menu, MenuItem, Stack, Typography } from "@mui/material";
import { useEffect, useState } from "react";
import useSWR from "swr";
import { hideOwnModel } from "config";
import { useChat } from "providers/ChatProvider";
import type { Model } from "services/api/types";
import { currentModel, modelCaption, offeredModels } from "./modelChoice";

// The composer's model menu. The list comes from the server (GET /api/v1/models), so Claude is
// offered only while the server has it switched on (ADR 0030), and is marked as leaving the
// network wherever it shows.
const ModelDropdown = (): JSX.Element => {
  const { modelId, setModel } = useChat();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const { data } = useSWR<Model[]>("/models");
  const offered = offeredModels(data, hideOwnModel);
  const current = currentModel(offered, modelId);

  useEffect(() => {
    // A model the server no longer offers (Claude switched off) must not stay picked.
    if (current.id !== modelId) setModel(current.id);
  }, [current.id, modelId, setModel]);

  return (
    <>
      <Button
        size="small"
        onClick={(e) => { setAnchor(e.currentTarget); }}
        aria-haspopup="menu"
        aria-label={
          current.external ? `Model: ${current.name}, sent outside your network` : `Model: ${current.name}`
        }
        startIcon={
          current.external ? <Icon icon="material-symbols:cloud-upload-outline-rounded" width={16} /> : undefined
        }
        endIcon={<Icon icon="material-symbols:expand-more-rounded" width={16} />}
        sx={{
          textTransform: "none",
          color: current.external ? "warning.main" : "var(--color-text)",
          border: "1px solid",
          borderColor: current.external ? "warning.main" : "var(--color-line)",
          borderRadius: 2,
          px: 1.25,
          height: 36,
        }}
      >
        {current.name}
      </Button>
      <Menu
        anchorEl={anchor}
        open={Boolean(anchor)}
        onClose={() => { setAnchor(null); }}
        anchorOrigin={{ vertical: "top", horizontal: "left" }}
        transformOrigin={{ vertical: "bottom", horizontal: "left" }}
        slotProps={{ paper: { sx: { minWidth: 280, borderRadius: 2 } } }}
      >
        {offered.map((m) => (
          <MenuItem
            key={m.id}
            selected={m.id === current.id}
            onClick={() => {
              setModel(m.id);
              setAnchor(null);
            }}
          >
            <Stack sx={{ flex: 1 }}>
              <Typography variant="body2" sx={{ fontWeight: 500 }}>
                {m.name}
              </Typography>
              <Typography variant="caption" color={m.external ? "warning.main" : "text.secondary"}>
                {modelCaption(m)}
              </Typography>
            </Stack>
          </MenuItem>
        ))}
      </Menu>
    </>
  );
};

export default ModelDropdown;
