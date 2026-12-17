import { Link as RouterLink } from "react-router";
import { Icon } from "@iconify/react";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AgentLevelChip, { type AgentLevel } from "components/sections/agents/AgentLevelChip";
import StatusChip, { type StatusTone } from "components/common/StatusChip";

export interface AgentCardData {
  id: string;
  name: string;
  dept: string;
  level: AgentLevel;
  trigger: string;
  status: "active" | "draft" | "paused";
  on: boolean;
  runs: number;
  ok: number;
  savedText: string;
}

const statusTone: Record<AgentCardData["status"], StatusTone> = {
  active: "ok",
  draft: "draft",
  paused: "warn",
};

const AgentCard = ({ a }: { a: AgentCardData }): JSX.Element => (
  <Paper
    component={RouterLink}
    to={`/agent/${a.id}`}
    elevation={0}
    sx={{
      p: 2.25,
      borderRadius: 3,
      bgcolor: "var(--color-bg2)",
      textDecoration: "none",
      color: "var(--color-text)",
      display: "flex",
      flexDirection: "column",
      gap: 1.25,
      "&:hover": { bgcolor: "var(--color-bg3)" },
    }}
  >
    <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
      <Box
        sx={{
          width: 42,
          height: 42,
          borderRadius: 2,
          bgcolor: "var(--color-primary-l)",
          color: "var(--color-primary-t)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Icon icon="material-symbols:smart-toy-outline-rounded" width={22} />
      </Box>
      <Stack sx={{ flex: 1, minWidth: 0 }}>
        <Typography sx={{ fontWeight: 600, lineHeight: 1.3, overflowWrap: "anywhere" }}>{a.name}</Typography>
        <Typography variant="caption" sx={{ color: "text.secondary" }}>{a.dept}</Typography>
      </Stack>
      <AgentLevelChip level={a.level} />
    </Stack>
    <Typography variant="body2" sx={{ color: "text.secondary" }}>
      Trigger: {a.trigger}
    </Typography>
    <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
      <StatusChip tone={statusTone[a.status]} label={(a.status.charAt(0).toUpperCase()) + a.status.slice(1)} />
      <Typography variant="caption" sx={{ color: "text.secondary" }}>
        {a.runs === 0 ? "Never run" : `${String(a.runs)} runs, ${String(a.ok)}% clean, saves ${a.savedText}`}
      </Typography>
    </Stack>
  </Paper>
);

export default AgentCard;
