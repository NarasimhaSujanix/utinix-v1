import { useState } from "react";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

export interface SuggestDocDialogProps {
  open: boolean;
  onClose: () => void;
  onSuggest: (file: File | null, reason: string) => Promise<void> | void;
  /** The name of a badly read document this file is a better scan of. The owners still decide. */
  replaces?: string | undefined;
}

const REASON_MAX = 500;

/** The reason filled in for a better scan; the sender may change it. */
export const scanReason = (name: string): string => `Better scan of ${name}`.slice(0, REASON_MAX);

const SuggestDocDialog = ({ open, onClose, onSuggest, replaces }: SuggestDocDialogProps): JSX.Element => {
  const firstReason = replaces === undefined ? "" : scanReason(replaces);
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState(firstReason);

  const submit = async (): Promise<void> => {
    if (file === null) return;
    await onSuggest(file, reason);
    setFile(null);
    setReason(firstReason);
    onClose();
  };

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle sx={{ fontWeight: 700 }}>{replaces === undefined ? "Suggest a document" : "Send a better scan"}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          <Typography variant="body2" sx={{ color: "text.secondary" }}>
            {replaces === undefined
              ? "An owner reviews the file first. Nobody else can find it before that."
              : `It goes to the collection's owners for review and does not replace ${replaces} by itself. If an owner approves it and its file name is the same, it becomes that document's next version.`}
          </Typography>
          <Button variant="outlined" component="label" sx={{ alignSelf: "flex-start" }}>
            {file === null ? "Choose file" : file.name}
            <input
              type="file"
              hidden
              onChange={(e) => { setFile(e.target.files?.[0] ?? null); }}
            />
          </Button>
          <TextField
            label="Why does it belong here?"
            value={reason}
            onChange={(e) => { setReason(e.target.value); }}
            slotProps={{ htmlInput: { maxLength: REASON_MAX } }}
            multiline
            minRows={3}
          />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={file === null} onClick={() => void submit()}>
          Send to review
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default SuggestDocDialog;
