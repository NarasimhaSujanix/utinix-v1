// Agents › Runs & kill switch (/agents/runs).
// Every agent run. Stop one department's agents, or ask to stop everything.
// Data: agents.listAgentRuns, agents.stopDepartmentAgents, agents.stopAllAgents.
import Button from "@mui/material/Button";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import { Icon, Loadable, PageHeader, RowTable, Section } from "../../components";
import { StopAll, StopDepartment, runColumns } from "./agentParts";

export default function AgentsRunsPage() {
  const q = useApiQuery(api.listAgentRuns);
  const navigate = useNavigate();
  const [dialog, setDialog] = useState<"dept" | "all" | null>(null);
  return (
    <Section>
      <PageHeader
        title="Runs & kill switch"
        subtitle="Every agent run across the organisation. Stop one run, one agent, a department, or everything."
        actions={<>
          <Button startIcon={<Icon name="stop" fontSize="small" />} disabled={!q.data} onClick={() => { setDialog("dept"); }}>Stop a department</Button>
          <Button color="error" variant="contained" startIcon={<Icon name="stop" fontSize="small" />} onClick={() => { setDialog("all"); }}>Stop all agents</Button>
        </>}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <RowTable rows={v.items} columns={runColumns} onRowClick={(r) => { void navigate(`/agentrun/${r.id}`); }} rowLabel={(r) => `Open run ${r.id}`} />
            {dialog === "dept" ? <StopDepartment departments={v.departments} onClose={() => { setDialog(null); }} /> : null}
          </>
        )}
      </Loadable>
      {dialog === "all" ? <StopAll onClose={() => { setDialog(null); }} /> : null}
    </Section>
  );
}
