// Agents › one run (/agentrun/:id).
// Every step of the run: the system it used, the result, the time and why it was held.
// Data: agents.getAgentRun, agents.stopAgentRun.
import Button from "@mui/material/Button";
import { useState } from "react";
import { useParams } from "react-router";
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import { Callout, Crumbs, Icon, Loadable, NavLink, PageHeader, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";
import { StopRun } from "./agentParts";

export default function AgentRunPage() {
  const { id = "" } = useParams();
  const q = useApiQuery(api.getAgentRun, { runId: id });
  const [stopping, setStopping] = useState(false);
  return (
    <Section>
      <Crumbs items={[{ label: "Agents", to: "/agents/overview" }, { label: "Runs", to: "/agents/runs" }]} />
      <Loadable query={q}>
        {(r) => (
          <>
            <PageHeader
              title={`${r.agent} · ${r.id}`}
              subtitle={`Started ${r.started} · trigger: ${r.trigger} · runs as ${r.runsAs}`}
              actions={r.active ? <Button color="error" variant="contained" startIcon={<Icon name="stop" fontSize="small" />} onClick={() => { setStopping(true); }}>Stop this run</Button> : null}
            />
            <StatGrid stats={r.stats} />
            <RowTable
              rows={r.steps.map((s, i) => ({ ...s, id: String(i + 1) }))}
              columns={[
                { label: "#", width: "5%", render: (s) => s.id },
                { label: "Step", width: "33%", render: (s) => s.step },
                { label: "System", width: "18%", render: (s) => s.system },
                { label: "Result", width: "14%", render: (s) => <StatusChip label={s.result} /> },
                { label: "Time", width: "10%", render: (s) => <Text>{s.time}</Text> },
                { label: "Detail", width: "20%", render: (s) => <Text muted>{s.detail}</Text> },
              ]}
            />
            <Callout>Full inputs, outputs and model calls for each step are in <NavLink to="/monitoring/traces">Traces</NavLink>, kept for 180 days.</Callout>
          </>
        )}
      </Loadable>
      <StopRun runId={stopping ? id : null} onClose={() => { setStopping(false); }} />
    </Section>
  );
}
