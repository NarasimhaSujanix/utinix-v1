// Workflows › Overview (/workflows/overview).
// Runs that need attention, on-time share per workflow, when to use a workflow or an agent, and
// the rules every workflow follows.
// Data: workflows.getWorkflowsOverview.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import { Breakdown, Heading, Icon, Loadable, NavButton, NavLink, PageHeader, Panel, RowTable, Section, Split, StatGrid, Text } from "../../components";
import { NewWorkflow, wfStatus } from "./wfParts";

export default function WorkflowsOverviewPage() {
  const q = useApiQuery(api.getWorkflowsOverview);
  const [creating, setCreating] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Workflows"
        subtitle="Fixed processes that mix people, connected systems, assistants and agents. Every step is set in advance, officers approve by designation, and AI only acts in the steps you allow."
        actions={<><NavButton to="/workflows/templates" label="Templates" icon="book" /><Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setCreating(true); }}>New workflow</Button></>}
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <StatGrid stats={v.stats} />
            <Split>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <Heading>Needs attention</Heading>
                <RowTable
                  rows={v.attention}
                  columns={[
                    { label: "Run", width: "13%", render: (r) => <NavLink to={`/wfrun/${r.id}`}>{r.id}</NavLink> },
                    { label: "Workflow", width: "27%", render: (r) => r.workflow },
                    { label: "What happened", width: "40%", render: (r) => <Text>{r.note}</Text> },
                    { label: "Status", width: "20%", render: (r) => wfStatus(r.status) },
                  ]}
                  empty="Nothing needs attention."
                />
                <Heading>On time, by workflow</Heading>
                <Panel outlined><Breakdown items={v.onTime} /></Panel>
              </Box>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <Panel title="Workflows or agents?">
                  <Text>Use a <b>workflow</b> when the steps, approvers and deadlines are fixed by rule. Use an <b>agent</b> when the job needs judgement about what to do next. A workflow can call an agent as one step, and the agent keeps its own limits.</Text>
                  <NavLink to="/agents/overview">Agents</NavLink>
                </Panel>
                <Panel title="Rules for every workflow">
                  {v.rules.map((x) => <Box key={x} sx={{ display: "flex", gap: 1, fontSize: 13 }}><Icon name="check" fontSize="small" />{x}</Box>)}
                </Panel>
              </Box>
            </Split>
          </>
        )}
      </Loadable>
      {creating ? <NewWorkflow onClose={() => { setCreating(false); }} /> : null}
    </Section>
  );
}
