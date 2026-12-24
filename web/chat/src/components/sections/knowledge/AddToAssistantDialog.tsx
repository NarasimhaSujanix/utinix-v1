import { useState } from "react";
import useSWR from "swr";
import { useSnackbar } from "notistack";
import { Icon } from "@iconify/react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import FormControlLabel from "@mui/material/FormControlLabel";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import Dialog from "components/common/Dialog";
import { linkCollection } from "services/api/assistants";
import type { AssistantCardData } from "components/sections/assistants/AssistantCard";
import type { KnowledgeItem } from "services/api/knowledge";

export interface AddToAssistantDialogProps {
  open: boolean;
  onClose: () => void;
  collection: KnowledgeItem;
}

// Gives this collection to an assistant the user owns. The change lands in the assistant's draft.
const AddToAssistantDialog = ({ open, onClose, collection }: AddToAssistantDialogProps): JSX.Element => {
  const { enqueueSnackbar } = useSnackbar();
  const { data, isLoading } = useSWR<{ items: AssistantCardData[] }>(open ? "/assistants?scope=owned" : null);
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(false);
  const items = data?.items ?? [];
  const target = items.find((a) => a.id === picked);

  const close = (): void => {
    setPicked("");
    onClose();
  };

  const add = async (): Promise<void> => {
    if (!target) return;
    setBusy(true);
    try {
      await linkCollection(target.id, collection.id);
      enqueueSnackbar(`Added to the ${target.name} draft`, { variant: "success" });
      close();
    } catch {
      enqueueSnackbar("Could not add it. Try again.", { variant: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title="Add to an assistant you own"
      width="md"
      actions={
        <>
          <Button variant="outlined" onClick={close}>Cancel</Button>
          <Button variant="contained" disabled={!target || busy} onClick={() => void add()}>
            {busy ? "Adding..." : "Add to draft"}
          </Button>
        </>
      }
    >
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 2 }}>
        The assistant will search {collection.name}. People still only see passages they&apos;re allowed to open. The
        change goes into the assistant&apos;s draft; publishing runs its tests first.
      </Typography>
      {!isLoading && items.length === 0 && (
        <Typography>You don&apos;t own an assistant yet. Create one from Assistants first.</Typography>
      )}
      <RadioGroup aria-label="Assistant" value={picked} onChange={(e) => { setPicked(e.target.value); }} sx={{ gap: 1.5 }}>
        {items.map((a) => (
          <FormControlLabel
            key={a.id}
            value={a.id}
            control={<Radio size="small" />}
            sx={{ m: 0, px: 1.5, py: 1.25, border: "1px solid var(--color-line)", borderRadius: 3 }}
            label={
              <Stack direction="row" spacing={1.5} sx={{ alignItems: "center", ml: 0.5 }}>
                <Box sx={{ width: 32, height: 32, borderRadius: 2, flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center", bgcolor: "var(--color-secondary-l)", color: "var(--color-secondary-t)" }}>
                  <Icon icon={a.icon} width={18} />
                </Box>
                <Box>
                  <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>{a.name}</Typography>
                  <Typography variant="caption" sx={{ color: "text.secondary" }}>{a.desc}</Typography>
                </Box>
              </Stack>
            }
          />
        ))}
      </RadioGroup>
    </Dialog>
  );
};

export default AddToAssistantDialog;
