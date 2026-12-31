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
}

const SuggestDocDialog = ({ open, onClose, onSuggest }: SuggestDocDialogProps): JSX.Element => {
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");

  const submit = async (): Promise<void> => {
    if (file === null) return;
    await onSuggest(file, reason);
    setFile(null);
    setReason("");
    onClose();
  };

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle sx={{ fontWeight: 700 }}>Suggest a document</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          <Typography variant="body2" sx={{ color: "text.secondary" }}>
            An owner reviews the file first. Nobody else can find it before that.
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
            slotProps={{ htmlInput: { maxLength: 500 } }}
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
