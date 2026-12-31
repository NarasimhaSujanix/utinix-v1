import { useState } from "react";
import { useNavigate } from "react-router";
import useSWR from "swr";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import AuthLayout, { actionSx } from "layouts/AuthLayout";
import { axiosInstance } from "services/axios/client";
import type { Workspace } from "services/api/types";

const SignInPage = (): JSX.Element => {
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const navigate = useNavigate();
  const { data } = useSWR<Workspace[]>("/workspaces");
  const workspaces = data ?? [];
  const ws = picked !== "" ? picked : (workspaces[0]?.id ?? "");

  const signIn = async (): Promise<void> => {
    setBusy(true);
    setFailed(false);
    try {
      if (ws !== "") await axiosInstance.post(`/workspaces/${ws}:switch`);
      void navigate("/", { replace: true });
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <AuthLayout title="Sign in">
      <Typography sx={{ color: "text.secondary", mb: 4 }}>
        Use your office account. New here? Your Utinix administrator sets up your access.
      </Typography>
      {failed && <Alert severity="error" sx={{ mb: 3 }}>That did not work. Please try again.</Alert>}
      {workspaces.length > 0 && (
        <TextField
          select
          size="medium"
          variant="filled"
          label="Workspace"
          value={ws}
          onChange={(e) => {
            setPicked(e.target.value);
          }}
          slotProps={{
            input: {
              disableUnderline: true,
              // The filled field without its underline has no focus mark of its own (WCAG 2.4.7).
              sx: {
                borderRadius: "8px",
                "&.Mui-focused": { outline: "2px solid", outlineColor: "primary.main", outlineOffset: "2px" },
              },
            },
          }}
          sx={{ mb: 3 }}
        >
          {workspaces.map((w) => (
            <MenuItem key={w.id} value={w.id}>{w.name}</MenuItem>
          ))}
        </TextField>
      )}
      <Button
        variant="contained"
        size="large"
        fullWidth
        disabled={busy}
        onClick={() => void signIn()}
        sx={actionSx}
      >
        Continue with Workspace SSO
      </Button>
      <Typography variant="body2" sx={{ color: "text.secondary", mt: 2 }}>
        Your organisation manages your password. Resets happen there.
      </Typography>
    </AuthLayout>
  );
};

export default SignInPage;
