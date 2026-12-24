import { Link as RouterLink, useNavigate, useParams } from "react-router";
import useSWR from "swr";
import { useSnackbar } from "notistack";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import LinearProgress from "@mui/material/LinearProgress";
import Paper from "@mui/material/Paper";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import PageHeader from "components/common/PageHeader";
import StatusChip from "components/common/StatusChip";
import Tabs from "components/common/Tabs";
import AgentCard, { type AgentCardData } from "components/sections/agents/AgentCard";
import AgentLevelChip from "components/sections/agents/AgentLevelChip";
import { runLabel, runTone } from "components/sections/agents/runStatus";
import { paths } from "routes/paths";
import {
  createAgent,
  type AgentTemplate,
  type RunSummary,
} from "services/api/agents";

/** The tab an /agents/:view URL opens. "gallery" is My agents, "templates" is Ready-made. */
export const agentsTab = (view: string | undefined): "gallery" | "templates" | "runs" =>
  view === "runs" || view === "templates" ? view : "gallery";

const AgentsPage = (): JSX.Element => {
  const { view } = useParams<{ view?: string }>();
  const navigate = useNavigate();
  const { enqueueSnackbar } = useSnackbar();
  // The URL is the tab, so the side panel's links and the tabs here always agree.
  const tab = agentsTab(view);
  const setTab = (next: string): void => { void navigate(paths.agents(next)); };
  const { data: agentsData, isLoading: agentsLoading } = useSWR<{ items: AgentCardData[] }>("/agents");
  const { data: tplData } = useSWR<{ items: AgentTemplate[] }>(tab === "templates" ? "/agents/templates" : null);
  const { data: runsData } = useSWR<{ items: RunSummary[] }>("/runs", { refreshInterval: tab === "runs" ? 2000 : 0 });

  const agents = agentsData?.items ?? [];
  const runs = runsData?.items ?? [];
  const waiting = runs.filter((r) => r.status === "waitingForYou");

  const pickTemplate = async (t: AgentTemplate): Promise<void> => {
    try {
      const a = await createAgent({ templateId: t.id });
      enqueueSnackbar("Added as a draft. Test it on sample data first.", { variant: "success" });
      void navigate(paths.agent(a.id));
    } catch {
      enqueueSnackbar("Could not add the agent", { variant: "error" });
    }
  };

  return (
    <Box sx={{ px: { xs: 2.5, md: 5 }, py: { xs: 3, md: 4 }, maxWidth: 1280, mx: "auto" }}>
      <PageHeader
        title="Agents"
        description="Agents finish whole jobs: they plan the steps, use your systems as you, and stop for your approval before changing anything."
        actions={
          <Button
            variant="contained"
            component={RouterLink}
            to={paths.agentNew}
            startIcon={<Icon icon="material-symbols:add-rounded" width={18} />}
          >
            New agent
          </Button>
        }
      />
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { value: "gallery", label: "My agents" },
          { value: "templates", label: "Ready-made" },
          { value: "runs", label: "Runs" },
        ]}
      />

      {tab === "gallery" && (
        <>
          {waiting.length > 0 && (
            <Stack spacing={1} sx={{ mt: 3 }}>
              <Typography variant="h6" sx={{ fontWeight: 700 }}>Needs you</Typography>
              {waiting.map((r) => (
                <Paper
                  key={r.id}
                  elevation={0}
                  sx={{ p: 2, borderRadius: 3, border: "1.5px solid var(--color-warn-t)", display: "flex", alignItems: "center", gap: 2, flexWrap: "wrap" }}
                >
                  <Box sx={{ flex: 1, minWidth: 220 }}>
                    <Typography sx={{ fontWeight: 600 }}>{r.agentName}</Typography>
                    <Typography variant="body2" sx={{ color: "text.secondary" }}>
                      Waiting for your approval, started {r.startedAt}
                    </Typography>
                  </Box>
                  <Button variant="contained" component={RouterLink} to={paths.run(r.id)}>
                    Review and approve
                  </Button>
                </Paper>
              ))}
            </Stack>
          )}
          <Box
            sx={{
              mt: 3,
              display: "grid",
              gap: 2,
              gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))", md: "repeat(3, minmax(0, 1fr))" },
            }}
          >
            {agentsLoading && Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} variant="rounded" height={160} />
            ))}
            {!agentsLoading && agents.map((a) => <AgentCard key={a.id} a={a} />)}
          </Box>
        </>
      )}

      {tab === "templates" && (
        <Box
          sx={{
            mt: 3,
            display: "grid",
            gap: 2,
            gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))", md: "repeat(3, minmax(0, 1fr))" },
          }}
        >
          {(tplData?.items ?? []).map((t) => (
            <Paper
              key={t.id}
              elevation={0}
              sx={{ p: 2.25, borderRadius: 3, border: "1px solid var(--color-line)", display: "flex", flexDirection: "column", gap: 1.25 }}
            >
              <Stack direction="row" sx={{ alignItems: "center", justifyContent: "space-between" }}>
                <Box
                  sx={{ width: 42, height: 42, borderRadius: 2, bgcolor: "var(--color-secondary-l)", color: "var(--color-secondary-t)", display: "flex", alignItems: "center", justifyContent: "center" }}
                >
                  <Icon icon={t.icon} width={22} />
                </Box>
                <AgentLevelChip level={t.level} />
              </Stack>
              <Typography sx={{ fontWeight: 600, fontSize: 16 }}>{t.name}</Typography>
              <Typography variant="caption" sx={{ color: "text.secondary" }}>{t.dept}</Typography>
              <Typography variant="body2" sx={{ color: "text.secondary", flex: 1 }}>{t.desc}</Typography>
              <Button variant="contained" size="small" sx={{ alignSelf: "flex-start" }} onClick={() => void pickTemplate(t)}>
                Use this agent
              </Button>
            </Paper>
          ))}
        </Box>
      )}

      {tab === "runs" && (
        <Paper elevation={0} sx={{ mt: 3, borderRadius: 3, border: "1px solid var(--color-line)", overflow: "hidden" }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Agent</TableCell>
                <TableCell>Started</TableCell>
                <TableCell>By</TableCell>
                <TableCell>Progress</TableCell>
                <TableCell>Cost</TableCell>
                <TableCell>Status</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {runs.map((r) => (
                <TableRow
                  key={r.id}
                  hover
                  onClick={() => {
                    void navigate(paths.run(r.id));
                  }}
                  sx={{ cursor: "pointer", textDecoration: "none" }}
                >
                  <TableCell>
                    <Typography variant="body2" sx={{ fontWeight: 600 }}>{r.agentName}</Typography>
                    <Typography variant="caption" sx={{ color: "text.secondary" }}>
                      {r.id.toUpperCase()}{r.test ? " (test run)" : ""}
                    </Typography>
                  </TableCell>
                  <TableCell>{r.startedAt}</TableCell>
                  <TableCell>{r.by}</TableCell>
                  <TableCell sx={{ minWidth: 150 }}>
                    <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
                      <LinearProgress
                        variant="determinate"
                        value={r.total === 0 ? 0 : (r.done / r.total) * 100}
                        sx={{ flex: 1, height: 6, borderRadius: 3 }}
                      />
                      <Typography variant="caption">{r.done}/{r.total}</Typography>
                    </Stack>
                  </TableCell>
                  <TableCell>Rs {r.costINR}</TableCell>
                  <TableCell>
                    <StatusChip tone={runTone(r.status)} label={runLabel(r.status)} />
                  </TableCell>
                </TableRow>
              ))}
              {runs.length === 0 && (
                <TableRow>
                  <TableCell colSpan={6}>
                    <Stack sx={{ alignItems: "center", py: 4, color: "text.secondary" }}>
                      <Icon icon="material-symbols:play-circle-outline-rounded" width={40} />
                      <Box sx={{ mt: 1 }}>No runs yet.</Box>
                    </Stack>
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </Paper>
      )}
    </Box>
  );
};

export default AgentsPage;
