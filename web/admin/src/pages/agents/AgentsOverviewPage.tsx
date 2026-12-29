// Agents › Overview (/agents/overview).
// Runs now with a stop button, agents by autonomy level, runs stopped by limits or guardrails,
// the rules every agent follows, and the kill switch.
// Data: agents.getAgentsOverview, agents.stopAgentRun, agents.stopAllAgents.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { AgentRunRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { Breakdown, Heading, Icon, Loadable, Meter, NavButton, NavLink, PageHeader, Panel, RowTable, Section, Split, StatGrid, StatusChip, Text } from "../../components";
import { StopAll, StopRun } from "./agentParts";

export default function AgentsOverviewPage() {
  const q = useApiQuery(api.getAgentsOverview);
  const [stopping, setStopping] = useState<string | null>(null);
  const [killing, setKilling] = useState(false);
  const cols: Column<AgentRunRow>[] = [
    { label: "Run", width: "14%", render: (r) => <NavLink to={`/agentrun/${r.id}`}>{r.id}</NavLink> },
    { label: "Agent", width: "26%", render: (r) => r.agent },
    { label: "Current step", width: "34%", render: (r) => <Box><Text>{r.step}</Text>{r.status.startsWith("Waiting") ? <> <StatusChip label="Waiting for approval" tone="warn" /></> : null}</Box> },
    { label: "Progress", width: "14%", render: (r) => <Meter pct={r.progress} /> },
    { label: "", width: "12%", align: "right", render: (r) => <Button size="small" onClick={(e) => { e.stopPropagation(); setStopping(r.id); }}>Stop</Button> },
  ];
  return (
    <Section>
      <PageHeader
        title="Agents"
        subtitle="Agents finish multi-step jobs for staff: they plan, use connected systems as the person who started them, and stop for approval before changing anything. Here you set how far each may go."
        actions={<>
          <NavButton to="/agents/policy" label="Autonomy policy" icon="shield" />
          <Button color="error" variant="contained" startIcon={<Icon name="stop" fontSize="small" />} onClick={() => { setKilling(true); }}>Stop all agents</Button>
        </>}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <StatGrid stats={v.stats} />
            <Split>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <Heading>Running now</Heading>
                <RowTable rows={v.running} columns={cols} empty="Nothing running." />
                <Heading>Agents by autonomy level</Heading>
                <Panel outlined><Breakdown items={v.levels.map((l) => ({ label: l.label, value: l.count, pct: l.pct }))} /></Panel>
              </Box>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <Panel title="Stopped by limits and guardrails">
                  {v.stopped.map((r) => (
                    <Box key={r.id} sx={{ display: "flex", gap: 1, alignItems: "flex-start", fontSize: 13 }}>
                      <Icon name="alert" fontSize="small" />
                      <Box sx={{ flex: 1 }}><b>{r.agent}</b> · {r.step}<Box component="span" sx={{ display: "block", fontSize: 12, color: "text.disabled" }}>{r.id} · {r.started}</Box></Box>
                    </Box>
                  ))}
                  <NavLink to="/agents/runs">All runs</NavLink>
                </Panel>
                <Panel title="Rules for every agent">
                  {v.rules.map((x) => <Box key={x} sx={{ display: "flex", gap: 1, fontSize: 13 }}><Icon name="check" fontSize="small" />{x}</Box>)}
                </Panel>
              </Box>
            </Split>
          </>
        )}
      </Loadable>
      <StopRun runId={stopping} onClose={() => { setStopping(null); }} />
      {killing ? <StopAll onClose={() => { setKilling(false); }} /> : null}
    </Section>
  );
}
