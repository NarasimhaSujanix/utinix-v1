import { useState } from "react";
import Button from "@mui/material/Button";
import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { type ProfileForm } from "lib/profile";

export type ProfileValues = ProfileForm;

const SettingsProfile = ({
  initial,
  onSave,
}: {
  initial: ProfileValues;
  onSave: (v: ProfileValues) => Promise<void> | void;
}): JSX.Element => {
  const [v, setV] = useState(initial);
  const dirty = JSON.stringify(v) !== JSON.stringify(initial);
  return (
    <Paper elevation={0} sx={{ p: 3, borderRadius: 3, border: "1px solid var(--color-line)", bgcolor: "var(--color-surface)" }}>
      <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 2 }}>Profile</Typography>
      <Stack spacing={2}>
        <TextField label="Nickname" value={v.nickname} onChange={(e) => { setV((s) => ({ ...s, nickname: e.target.value })); }} />
        <TextField
          label="Department"
          value={v.dept}
          slotProps={{ input: { readOnly: true } }}
          helperText="From your organisation's directory. Ask your administrator if it is wrong."
        />
        <FormControl>
          <InputLabel>Language</InputLabel>
          <Select
            label="Language"
            value={v.lang}
            onChange={(e) => { setV((s) => ({ ...s, lang: e.target.value })); }}
          >
            <MenuItem value="en-IN">English (India)</MenuItem>
            <MenuItem value="hi-IN">हिन्दी</MenuItem>
            <MenuItem value="bn-IN">বাংলা</MenuItem>
            <MenuItem value="ta-IN">தமிழ்</MenuItem>
            <MenuItem value="te-IN">తెలుగు</MenuItem>
          </Select>
        </FormControl>
        <TextField
          label="What should Utinix AI know about your work?"
          value={v.context}
          onChange={(e) => { setV((s) => ({ ...s, context: e.target.value })); }}
          multiline
          minRows={4}
          helperText="Context Utinix AI reuses in every chat. Keep it short and specific."
        />
      </Stack>
      <Stack direction="row" spacing={1} sx={{ justifyContent: "flex-end", mt: 3 }}>
        <Button disabled={!dirty} onClick={() => { setV(initial); }}>Discard</Button>
        <Button variant="contained" disabled={!dirty} onClick={() => void onSave(v)}>Save</Button>
      </Stack>
    </Paper>
  );
};

export default SettingsProfile;
